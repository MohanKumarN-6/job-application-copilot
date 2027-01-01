import html
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ai_drafter import generate_application_packet
from queue_db import (
    get_connection,
    get_job,
    init_db,
    list_jobs_by_status,
    save_packet,
    set_job_status,
)

HOST = "127.0.0.1"
PORT = 8000


def render_board_page(jobs: list[dict], view: str = "PENDING") -> bytes:
    is_applied_view = view == "APPLIED"
    title_text = "Applied Jobs" if is_applied_view else "Bangalore Job Suggestions (Pending)"
    nav_link = '<a href="/">← Pending Dashboard</a>' if is_applied_view else '<a href="/applied">View Applied Jobs →</a>'

    rows_html = []
    for job in jobs:
        qid = urllib.parse.quote(job["job_id"])
        has_packet = "Ready" if (job.get("ai_resume") or job.get("ai_cover_letter")) else "Not generated"

        if is_applied_view:
            actions = (
                f'<a href="{html.escape(job["url"])}" target="_blank">Open Role ↗</a> | '
                f'<a href="/mark?id={qid}&status=PENDING&from=applied">Move to Pending</a>'
            )
        else:
            actions = (
                f'<a href="/prepare?id={qid}" style="background:#2563eb;color:#fff;padding:6px 10px;border-radius:6px;text-decoration:none;font-size:13px;">Prepare Resume</a> '
                f'<a href="{html.escape(job["url"])}" target="_blank" style="background:#0f172a;color:#fff;padding:6px 10px;border-radius:6px;text-decoration:none;font-size:13px;">Apply ↗</a> '
                f'<a href="/mark?id={qid}&status=APPLIED" style="color:#16a34a;font-size:13px;text-decoration:none;">Applied</a> '
                f'<a href="/mark?id={qid}&status=SKIPPED" style="color:#dc2626;font-size:13px;text-decoration:none;">Skip</a>'
            )

        rows_html.append(f"""
        <tr>
          <td><strong>{job['match_score']}%</strong></td>
          <td><strong>{html.escape(job['company'])}</strong></td>
          <td>{html.escape(job['title'])}<br><small style="color:#64748b;">Packet: {has_packet}</small></td>
          <td>{html.escape(job.get('location') or '')}</td>
          <td style="white-space:nowrap;">{actions}</td>
        </tr>
        """)

    body = "\n".join(rows_html) or f'<tr><td colspan="5">No {view.lower()} Bangalore jobs right now.</td></tr>'
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>{title_text}</title>
    <style>body{{font-family:system-ui,sans-serif;margin:24px;background:#f8fafc}}table{{width:100%;border-collapse:collapse;background:#fff}}th,td{{padding:10px 12px;border-bottom:1px solid #e2e8f0;text-align:left}}</style>
    </head><body>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
      <h2 style="margin:0;">{title_text}</h2>
      <div>{nav_link}</div>
    </div>
    <table><thead><tr><th>Match</th><th>Company</th><th>Role</th><th>Location</th><th>Actions</th></tr></thead><tbody>{body}</tbody></table>
    </body></html>"""
    return page.encode("utf-8")


def render_prepare_page(job: dict) -> bytes:
    qid = html.escape(job["job_id"])
    jd = html.escape(job.get("description") or "No JD text stored; re-run fetcher.")
    resume_txt = html.escape(job.get("ai_resume") or "")
    cover_txt = html.escape(job.get("ai_cover_letter") or "")
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Prepare Application</title>
    <style>body{{font-family:system-ui,sans-serif;margin:24px;max-width:1000px;background:#f8fafc}}textarea{{width:100%;font-family:monospace;padding:10px}}button{{background:#2563eb;color:#fff;border:0;padding:10px 16px;border-radius:6px;cursor:pointer}}</style>
    </head><body>
    <p><a href="/">← Back to Pending</a> | <a href="/applied">Applied Jobs</a> | <a href="{html.escape(job['url'])}" target="_blank">Open Job Posting ↗</a></p>
    <h2>{html.escape(job['company'])} — {html.escape(job['title'])}</h2>
    <form method="post" action="/prepare?id={qid}"><button type="submit">Prepare Resume &amp; Cover Letter</button></form>
    <h3>Job Description</h3>
    <div style="background:#fff;padding:14px;border:1px solid #e2e8f0;max-height:240px;overflow:auto;white-space:pre-wrap;">{jd}</div>
    <h3>Tailored ATS Resume</h3>
    <textarea rows="18" readonly>{resume_txt}</textarea>
    <h3>Cover Letter</h3>
    <textarea rows="8" readonly>{cover_txt}</textarea>
    </body></html>"""
    return page.encode("utf-8")


class JobUIHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/mark":
            job_id = params.get("id", [""])[0]
            new_status = params.get("status", [""])[0].upper()
            origin = params.get("from", [""])[0]
            if job_id and new_status in ("PENDING", "APPLIED", "SKIPPED"):
                with get_connection() as conn:
                    init_db(conn)
                    set_job_status(conn, job_id, new_status)
            target = "/applied" if origin == "applied" else "/"
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
            return

        if parsed.path == "/prepare":
            job_id = params.get("id", [""])[0]
            with get_connection() as conn:
                init_db(conn)
                job = get_job(conn, job_id)
            if not job:
                self.send_error(404, "Job not found")
                return
            self._send_html(render_prepare_page(job))
            return

        with get_connection() as conn:
            init_db(conn)
            if parsed.path == "/applied":
                jobs = list_jobs_by_status(conn, "APPLIED")
                self._send_html(render_board_page(jobs, view="APPLIED"))
            else:
                jobs = list_jobs_by_status(conn, "PENDING")
                self._send_html(render_board_page(jobs, view="PENDING"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/prepare":
            job_id = params.get("id", [""])[0]
            with get_connection() as conn:
                init_db(conn)
                job = get_job(conn, job_id)
                if not job:
                    self.send_error(404, "Job not found")
                    return
                packet = generate_application_packet(job)
                save_packet(conn, job_id, packet["ats_resume"], packet["cover_letter"])
            self.send_response(303)
            self.send_header("Location", f"/prepare?id={urllib.parse.quote(job_id)}")
            self.end_headers()
            return
        self.send_error(404)

    def _send_html(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), JobUIHandler)
    print(f"Pending UI: http://{HOST}:{PORT} | Applied UI: http://{HOST}:{PORT}/applied")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
