import os
import json
import threading
from datetime import datetime, timezone
from flask import Flask, render_template, request, jsonify
from scraper import scrape_sync

app = Flask(__name__)

# In-memory cache of last scrape result
_cache = {
    "result": None,
    "running": False,
    "progress": 0,
    "progress_msg": "",
}
_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/scrape", methods=["POST"])
def api_scrape():
    """Kick off a scrape job in a background thread."""
    data = request.get_json(force=True)
    keyword = (data.get("keyword") or "").strip()
    time_filter = data.get("time_filter", "24h")

    if not keyword:
        return jsonify({"error": "keyword is required"}), 400

    with _lock:
        if _cache["running"]:
            return jsonify({"error": "A scrape is already running. Please wait."}), 429

        _cache["running"] = True
        _cache["progress"] = 0
        _cache["progress_msg"] = "Starting scrape..."
        _cache["result"] = None

    def run():
        try:
            with _lock:
                _cache["progress_msg"] = f"Scanning {len(__import__('companies').COMPANIES)} companies in parallel..."
                _cache["progress"] = 10
            result = scrape_sync(keyword, time_filter)
            with _lock:
                _cache["result"] = result
                _cache["progress"] = 100
                _cache["progress_msg"] = "Done!"
        except Exception as e:
            with _lock:
                _cache["result"] = {"error": str(e), "jobs": [], "total_jobs": 0}
                _cache["progress_msg"] = f"Error: {e}"
        finally:
            with _lock:
                _cache["running"] = False

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return jsonify({"status": "started"})


@app.route("/api/status")
def api_status():
    with _lock:
        return jsonify({
            "running": _cache["running"],
            "progress": _cache["progress"],
            "progress_msg": _cache["progress_msg"],
            "has_result": _cache["result"] is not None,
        })


@app.route("/api/results")
def api_results():
    with _lock:
        result = _cache["result"]
    if result is None:
        return jsonify({"error": "No results yet. Run a scrape first."}), 404
    return jsonify(result)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=True, host="0.0.0.0", port=port)
