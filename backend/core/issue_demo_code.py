"""Offline local-demo recovery; run only on the trusted developer machine.

Issue or replace a private citizen verification code for a fictional ticket.
This deliberately has no HTTP endpoint and is not a production recovery flow.
"""
import argparse,os
from pathlib import Path
from backend.core.database import initialize,transaction
from backend.core.security import issue_citizen_token

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ticket_id")
    parser.add_argument("--confirm-fictional",action="store_true",required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[2]
    path=Path(os.getenv("JANSETU_DB",root/"data"/"jansetu.db"))
    if not path.is_file():parser.error("Existing database not found.")
    initialize(path)
    with transaction(path,write=True) as db:
        if not db.execute("SELECT 1 FROM tickets WHERE id=?",(args.ticket_id,)).fetchone():parser.error("Ticket not found")
        db.execute("DELETE FROM citizen_capabilities WHERE ticket=?",(args.ticket_id,))
        token=issue_citizen_token(db,args.ticket_id)
    print("New private demo verification code (previous code revoked):",token)
if __name__=="__main__":main()
