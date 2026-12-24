import argparse

from queue_db import get_connection, init_db, list_jobs


def mark_status(job_id: str, new_status: str) -> None:
    with get_connection() as conn:
        init_db(conn)
        cur = conn.execute(
            "UPDATE job_queue SET status = ?, updated_at = datetime('now') WHERE job_id = ?",
            (new_status, job_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            print(f"No job found with ID: {job_id}")
        else:
            print(f"Updated {job_id} -> {new_status}")


def show_jobs(location_filter: str | None = None, status_filter: str | None = None) -> None:
    with get_connection() as conn:
        init_db(conn)
        rows = list_jobs(conn)

    for row in rows:
        if status_filter and row["status"] != status_filter.upper():
            continue
        if location_filter and location_filter.lower() not in (row["location"] or "").lower():
            continue
        print(
            f"[{row['status']}] {row['job_id']} | {row['match_score']}% | "
            f"{row['company']} — {row['title']} ({row['location']})\n"
            f"  URL: {row['url']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Job Application Copilot CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="List jobs in queue")
    list_cmd.add_argument("--location", help="Filter by location text (e.g., bangalore)")
    list_cmd.add_argument("--status", help="Filter by status (PENDING_REVIEW, APPLIED, SKIPPED)")

    mark_cmd = sub.add_parser("mark", help="Update job status")
    mark_cmd.add_argument("job_id", help="Job ID from the list output")
    mark_cmd.add_argument("status", choices=["PENDING_REVIEW", "APPLIED", "SKIPPED"])

    args = parser.parse_args()
    if args.command == "list":
        show_jobs(args.location, args.status)
    elif args.command == "mark":
        mark_status(args.job_id, args.status)


if __name__ == "__main__":
    main()
