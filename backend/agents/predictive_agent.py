"""Agent 05: leakage-aware duration regression and SLA-risk classification.

Small synthetic dataset: Ridge and logistic regression with pre-submission
policy metadata. Serialize numeric parameters as JSON; no pickle loading.
"""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
import sqlite3
from pathlib import Path
import tempfile
from backend.services import datasets
from backend.agents.memory_agent import allowed_history

VERSION=1
MODEL="ridge-duration + logistic-sla"
DEFAULT_PATH=Path(__file__).resolve().parents[2]/"ml"/"artifacts"/"sla_model.json"
RISK_THRESHOLD=.70
DUE_SOON_HOURS=24
PRIORITIES=("LOW","MEDIUM","HIGH","CRITICAL")


class PredictionUnavailable(Exception):
    pass


def artifact_path():
    return Path(os.environ.get("JANSETU_SLA_MODEL",DEFAULT_PATH))


def fingerprint(ds):
    raw=json.dumps({"version":VERSION,"master":{k:v.model_dump(mode="json") for k,v in ds.categories.items()},
                    "history":ds.history},ensure_ascii=False,sort_keys=True,separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def feature_names(ds):
    # All of these values are known from the policy master on submission.
    cats=sorted(k for k,v in ds.categories.items() if v.auto_resolution_allowed and not v.sensitive and not v.identity_hiding)
    depts=sorted({ds.categories[k].responsible_department_id for k in cats})
    return ["category:"+v for v in cats]+["department:"+v for v in depts]+["priority:"+v for v in PRIORITIES]+["sla_days_div_10"]


def features(names,category_id,department_id,priority,sla_days):
    flags={"category:"+category_id,"department:"+department_id,"priority:"+priority}
    if not flags.issubset(set(names)):
        raise PredictionUnavailable("Unseen policy metadata; manual review required.")
    return [float(sla_days)/10 if n=="sla_days_div_10" else float(n in flags) for n in names]


def observations(ds):
    rows=[]
    for r in allowed_history(ds):
        rule=ds.categories[r["category_id"]]
        # Exclude unusable and unresolved/censored rows, and any policy drift.
        if not rule.auto_resolution_allowed or r["status"] not in ("Closed","Resolved") or not r["resolution_date"]:
            continue
        submitted, resolved=date.fromisoformat(r["submission_date"]),date.fromisoformat(r["resolution_date"])
        elapsed=(resolved-submitted).days
        if elapsed<0 or r["department_id"]!=rule.responsible_department_id or r["priority"]!=rule.default_priority or int(r["sla_days"])!=rule.sla_days:
            continue
        rows.append({"id":r["grievance_id"],"submitted":submitted,"resolved":resolved,"duration":elapsed,
                     "breach":int(elapsed>rule.sla_days),"rule":rule})
    return sorted(rows,key=lambda r:(r["submitted"],r["id"]))


def chronological_split(rows):
    if len(rows)<50:
        raise PredictionUnavailable("Not enough completed safe records to train and evaluate.")
    cutoff=rows[int(len(rows)*.8)]["submitted"]
    # Labels must already have been observable before the test period.
    train=[r for r in rows if r["submitted"]<cutoff and r["resolved"]<cutoff]
    test=[r for r in rows if r["submitted"]>=cutoff]
    if len(train)<30 or len(test)<10 or len({r["breach"] for r in train})<2:
        raise PredictionUnavailable("Insufficient chronological train/test coverage.")
    return train,test,cutoff


def _matrix(rows,names):
    return [features(names,r["rule"].category_id,r["rule"].responsible_department_id,r["rule"].default_priority,r["rule"].sla_days) for r in rows]


def train(ds=None,path=None):
    ds=ds if ds is not None else datasets.load_datasets()
    path=Path(path) if path is not None else artifact_path()
    try:
        import numpy as np
        import sklearn
        from sklearn.linear_model import Ridge,LogisticRegression
        from sklearn.metrics import mean_absolute_error,mean_squared_error,accuracy_score,f1_score,roc_auc_score,brier_score_loss
    except ImportError:
        raise PredictionUnavailable("Install the predictive dependencies: pip install -r requirements-predictive.txt") from None
    rows=observations(ds)
    training,testing,cutoff=chronological_split(rows)
    names=feature_names(ds)
    print(f"Training on {len(training)} completed cases; chronological holdout: {len(testing)} cases.",flush=True)
    X=_matrix(training,names); Xt=_matrix(testing,names)
    y=[r["duration"] for r in training]; yt=[r["duration"] for r in testing]
    z=[r["breach"] for r in training]; zt=[r["breach"] for r in testing]
    reg=Ridge(alpha=5.0).fit(X,y)
    clf=LogisticRegression(C=.5,solver="lbfgs",max_iter=1000,random_state=42).fit(X,z)
    predicted=np.maximum(0,reg.predict(Xt)); prob=clf.predict_proba(Xt)[:,1]; cls=(prob>=.5).astype(int)
    # Accuracy/F1 describe the standard 0.5 classification decision, while
    # operational review uses the separately stated 0.70 score threshold.
    baseline_days=float(np.median(y)); prevalence=float(np.mean(z))
    baseline_class=int(prevalence>=.5)
    metrics={"mae_days":round(float(mean_absolute_error(yt,predicted)),4),
             "rmse_days":round(float(mean_squared_error(yt,predicted)**.5),4),
             "median_baseline_mae_days":round(float(mean_absolute_error(yt,[baseline_days]*len(yt))),4),
             "accuracy_at_0_5":round(float(accuracy_score(zt,cls)),4),
             "f1_at_0_5":round(float(f1_score(zt,cls,zero_division=0)),4),
             "majority_baseline_accuracy":round(float(accuracy_score(zt,[baseline_class]*len(zt))),4),
             "roc_auc":round(float(roc_auc_score(zt,prob)),4) if len(set(zt))==2 else None,
             "brier_score":round(float(brier_score_loss(zt,prob)),4),
             "prevalence_baseline_brier":round(float(brier_score_loss(zt,[prevalence]*len(zt))),4)}
    artifact={"version":VERSION,"model":MODEL,"fingerprint":fingerprint(ds),
              "trained_at":datetime.now(timezone.utc).isoformat(),"sklearn_version":sklearn.__version__,
              "features":names,"regression":{"intercept":float(reg.intercept_),"weights":reg.coef_.tolist()},
              "classifier":{"intercept":float(clf.intercept_[0]),"weights":clf.coef_[0].tolist()},
              "evaluation":{"total_history":len(ds.history),"permitted_history":len(allowed_history(ds)),
                            "completed_usable":len(rows),"train":len(training),"test":len(testing),
                            "purged":len(rows)-len(training)-len(testing),"cutoff":cutoff.isoformat(),
                            "train_breaches":sum(z),"test_breaches":sum(zt),"metrics":metrics}}
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,suffix=".json",delete=False) as f:
            tmp=Path(f.name);json.dump(artifact,f,indent=2,allow_nan=False)
        os.replace(tmp,path)
    except OSError:
        raise PredictionUnavailable("Could not save the predictive model.") from None
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)
    return artifact


def load(ds,path=None):
    path=Path(path) if path is not None else artifact_path()
    if not path.is_file():
        raise PredictionUnavailable("Model not trained. Run python -m backend.agents.predictive_agent train")
    try:
        if path.stat().st_size>1_000_000:raise ValueError("oversized")
        a=json.loads(path.read_text(encoding="utf-8"))
        if a["version"]!=VERSION or a["model"]!=MODEL or a["fingerprint"]!=fingerprint(ds) or a["features"]!=feature_names(ds):
            raise PredictionUnavailable("Predictive model is stale. Retrain against the current dataset and master.")
        for key in ("regression","classifier"):
            b=a[key]
            if len(b["weights"])!=len(a["features"]) or not all(type(v) in (int,float) and math.isfinite(v) for v in [b["intercept"],*b["weights"]]):
                raise ValueError("invalid model")
        e=a["evaluation"]
        required=("total_history","permitted_history","completed_usable","train","test","purged","train_breaches","test_breaches")
        if any(type(e[k]) is not int or e[k]<0 for k in required) or e["train"]+e["test"]+e["purged"]!=e["completed_usable"]:
            raise ValueError("invalid sample counts")
        expected_metrics={"mae_days","rmse_days","median_baseline_mae_days","accuracy_at_0_5","f1_at_0_5","majority_baseline_accuracy","roc_auc","brier_score","prevalence_baseline_brier"}
        if set(e["metrics"])!=expected_metrics or any(v is not None and (type(v) not in (int,float) or not math.isfinite(v)) for v in e["metrics"].values()):
            raise ValueError("invalid metrics")
        date.fromisoformat(e["cutoff"]); datetime.fromisoformat(a["trained_at"])
        return a
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        raise PredictionUnavailable("Predictive model file is invalid. Retrain locally.") from None


def predict(a,rule):
    x=features(a["features"],rule.category_id,rule.responsible_department_id,rule.default_priority,rule.sla_days)
    def linear(name):
        b=a[name]
        value=b["intercept"]+sum(w*v for w,v in zip(b["weights"],x))
        if not math.isfinite(value):
            raise PredictionUnavailable("Nonfinite model prediction.")
        return value
    duration=max(0.,linear("regression"))
    logit=linear("classifier")
    risk=1/(1+math.exp(-max(-700,min(700,logit))))
    return round(duration,2),round(risk,4)


def main():
    p=argparse.ArgumentParser(description="Train or inspect the local synthetic SLA prediction model")
    p.add_argument("command",choices=["train","status"])
    p.add_argument("--database",type=Path,help="Use the active policy from an existing, initialized JanSetu SQLite database")
    args=p.parse_args()
    try:
        if args.database is not None:
            if not args.database.is_file():
                raise PredictionUnavailable("Database not found; start JanSetu with the intended database first.")
            ds=datasets.load_datasets(path=args.database)
        else:
            ds=datasets.load_datasets()
        a=train(ds) if args.command=="train" else load(ds)
        print(json.dumps({"ready":True,"model":a["model"],"policy_version":ds.version,"trained_at":a["trained_at"],
                          "evaluation":a["evaluation"]},ensure_ascii=False,indent=2))
    except (datasets.DatasetError,PredictionUnavailable) as exc:
        p.exit(1,str(exc)+"\n")
    except sqlite3.Error:
        p.exit(1,"Could not read the initialized policy database; start JanSetu and verify the database path.\n")


if __name__=="__main__":
    main()
