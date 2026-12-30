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


def cached_artifact_path(ds):
    """One immutable model identity per training-input fingerprint, not active version."""
    legacy=artifact_path()
    return legacy.parent / (legacy.stem + ".by-policy") / (fingerprint(ds) + ".json")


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
    _save_artifact(artifact,path)
    return artifact


def _save_artifact(artifact,path):
    path=Path(path)
    tmp=None
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,suffix=".json",delete=False) as f:
            tmp=Path(f.name);json.dump(artifact,f,indent=2,allow_nan=False)
        os.replace(tmp,path)
    except OSError:
        raise PredictionUnavailable("Could not save the predictive model.") from None
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)


def load(ds,path=None):
    # Explicit paths keep the original strict behavior (tests and custom tools).
    if path is not None:
        return _load_path(ds,Path(path))
    cached=cached_artifact_path(ds)
    if cached.is_file():
        try:
            return _load_path(ds,cached)
        except PredictionUnavailable as error:
            # A valid legacy file is acceptable; never use a mismatched model.
            try:return _load_path(ds,artifact_path())
            except PredictionUnavailable:raise error from None
    return _load_path(ds,artifact_path())


def _load_path(ds,path):
    if not path.is_file():
        raise PredictionUnavailable("Model not trained. Restart JanSetu or run predictive_agent prepare-all for the intended database.")
    try:
        if path.stat().st_size>1_000_000:raise ValueError("oversized")
        a=json.loads(path.read_text(encoding="utf-8"))
        if a["version"]!=VERSION or a["model"]!=MODEL or a["fingerprint"]!=fingerprint(ds) or a["features"]!=feature_names(ds):
            raise PredictionUnavailable("Predictive model is stale. Restart JanSetu or prepare models for the current dataset and master.")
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


def ensure_cached(ds):
    """Repair missing/invalid cache files; retain valid models and training timestamps."""
    path=cached_artifact_path(ds)
    try:
        return _load_path(ds,path),"reused"
    except PredictionUnavailable:
        pass
    try:
        legacy=_load_path(ds,artifact_path())
    except PredictionUnavailable:
        legacy=None
    if legacy is not None:
        _save_artifact(legacy,path)
        return _load_path(ds,path),"migrated"
    train(ds,path)
    return _load_path(ds,path),"trained"


def prepare_all(database):
    """Prepare V1 through V4 without activating a policy or reading citizen records.

    Stored validated snapshots take precedence; not-yet-imported bundled snapshots
    are validated in memory to make the normal forward upgrade ready too.
    All training and file writes occur after the DB read connection is closed.
    """
    from backend.core.database import transaction
    from backend.services import live_policy
    database=Path(database)
    if not database.is_file():
        raise PredictionUnavailable("Database not found; start JanSetu with the intended database first.")
    base=datasets.load_datasets()
    prepared={}; failures={}
    with transaction(database) as db:
        imported=set(live_policy.available_versions(db))
        current=live_policy.active_version(db)
        for version in live_policy.VERSIONS:
            try:
                if version in imported:
                    ds=live_policy._dataset_for(db,version,base)
                else:
                    ds=live_policy.dataset_from(live_policy.validate(version),base)
                prepared[version]=live_policy._validate_switch_dataset(ds,base)
            except (live_policy.UpdateError,datasets.DatasetError,ValueError,TypeError,KeyError):
                failures[version]="Policy snapshot cannot be validated; no model prepared."
    results=[]
    for version in live_policy.VERSIONS:
        if version in failures:
            results.append({"policy_version":version,"ready":False,"message":failures[version]})
            continue
        try:
            artifact,action=ensure_cached(prepared[version])
            results.append({"policy_version":version,"ready":True,"action":action,
                            "trained_at":artifact["trained_at"],"fingerprint":artifact["fingerprint"]})
        except PredictionUnavailable as exc:
            results.append({"policy_version":version,"ready":False,"message":str(exc)})
        except (OSError,ValueError,RuntimeError,ArithmeticError):
            results.append({"policy_version":version,"ready":False,"message":"Local model preparation failed; deadline monitoring remains available."})
    return {"active_version":current,"ready":all(r["ready"] for r in results),"models":results}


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
    p.add_argument("command",choices=["train","status","prepare-all"])
    p.add_argument("--database",type=Path,help="Use the active policy from an existing, initialized JanSetu SQLite database")
    args=p.parse_args()
    try:
        if args.command=="prepare-all":
            database=args.database or Path(os.environ.get("JANSETU_DB",Path(__file__).resolve().parents[2]/"data"/"jansetu.db"))
            result=prepare_all(database)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            if not result["ready"]:p.exit(1,"One or more policy models are unavailable; see results above.\n")
            return
        if args.database is not None:
            if not args.database.is_file():
                raise PredictionUnavailable("Database not found; start JanSetu with the intended database first.")
            ds=datasets.load_datasets(path=args.database)
        else:
            ds=datasets.load_datasets()
        if args.command=="train":
            # Preserve the legacy CLI output for existing integrations, but refresh
            # the selected fingerprint too so manual training is never shadowed.
            a=train(ds)
            _save_artifact(a,cached_artifact_path(ds))
        else:
            a=load(ds)
        print(json.dumps({"ready":True,"model":a["model"],"policy_version":ds.version,"trained_at":a["trained_at"],
                          "evaluation":a["evaluation"]},ensure_ascii=False,indent=2))
    except (datasets.DatasetError,PredictionUnavailable) as exc:
        p.exit(1,str(exc)+"\n")
    except sqlite3.Error:
        p.exit(1,"Could not read the initialized policy database; start JanSetu and verify the database path.\n")


if __name__=="__main__":
    main()
