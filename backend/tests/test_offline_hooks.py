"""The supported offline hooks RW_TRANSPORT and RW_FROZEN_NOW (rowfrog/offline.py, decision 0086).

The Pi simulator builds on them, so each check runs as a real process with the variables set,
the way the harness starts the publisher.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
FROZEN = "2026-11-22T04:05:00+00:00"

ANSWERS = '''
import httpx

def answer(request):
    return httpx.Response(200, json={"host": request.url.host, "path": request.url.path})

async def slow_answer(request):
    from rowfrog import offline
    await offline.real_sleep(0.2)
    return httpx.Response(200, json={"slow": True})
'''


def run(tmp_path, code, **env):
    (tmp_path / "answers.py").write_text(ANSWERS)
    script = tmp_path / "main.py"
    script.write_text(textwrap.dedent(code))
    environ = {k: v for k, v in os.environ.items() if k not in ("PUBLISH_UPLOAD", "RW_TRANSPORT", "RW_FROZEN_NOW")}
    environ.update({k: v.replace("ANSWERS", str(tmp_path / "answers.py")) for k, v in env.items()})
    environ["PYTHONPATH"] = os.pathsep.join([str(BACKEND), str(REPO / "scripts")])
    # A proxy that does not exist: a request that got past the hook would fail, not reach the internet.
    environ["HTTPS_PROXY"] = environ["HTTP_PROXY"] = "http://127.0.0.1:9"
    return subprocess.run([sys.executable, str(script)], cwd=REPO, env=environ, capture_output=True, text=True, timeout=120)


def test_without_the_variables_nothing_changes(tmp_path):
    done = run(tmp_path, """
        import datetime, httpx
        from rowfrog import api, offline
        assert offline.install() is False
        assert api.datetime is datetime.datetime
        assert httpx.HTTPTransport.handle_request.__module__.startswith("httpx")
        print("ok")
    """)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


def test_every_request_is_answered_by_the_handler_and_the_clock_stands(tmp_path):
    done = run(tmp_path, """
        import asyncio, time, httpx
        import publish_static  # installs the hooks at import, as in a real run
        from rowfrog import api, call_log, source_status
        from rowfrog.sources import open_meteo

        assert httpx.Client().get("https://api.open-meteo.com/v1/forecast").json()["host"] == "api.open-meteo.com"

        async def both():
            async with httpx.AsyncClient() as client:
                first = (await client.get("https://maps.dwd.de/geoserver/dwd/wms")).json()
            start = time.monotonic()
            await asyncio.sleep(30)  # retry pauses are skipped
            await open_meteo._pace(10_000)  # and so is the Open-Meteo pacing
            return first, time.monotonic() - start
        first, waited = asyncio.run(both())
        assert first["path"] == "/geoserver/dwd/wms", first
        assert waited < 1, waited

        now = publish_static.datetime.now(publish_static.timezone.utc)
        assert now.isoformat() == "2026-11-22T04:05:00+00:00", now
        assert api._now().isoformat() == "2026-11-22T04:05:00+00:00"
        assert call_log.datetime.now().isoformat() == "2026-11-22T04:05:00"
        print("ok")
    """, RW_TRANSPORT="ANSWERS:answer", RW_FROZEN_NOW=FROZEN)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


def test_sample_answers_are_counted_like_real_ones(tmp_path):
    # The hook sits below source_status' counting, so the call log and the sources status see them.
    done = run(tmp_path, """
        import httpx
        from rowfrog import offline, source_status
        offline.install()
        seen = []
        source_status.LISTENERS.append(lambda source, request, response, error: seen.append((source, response.status_code)))
        source_status.hook_httpx()
        httpx.Client().get("https://api.open-meteo.com/v1/forecast")
        assert seen == [("openmeteo", 200)], seen
        print("ok")
    """, RW_TRANSPORT="ANSWERS:answer")
    assert done.returncode == 0, done.stderr


def test_an_async_handler_can_take_as_long_as_a_real_answer(tmp_path):
    done = run(tmp_path, """
        import asyncio, time, httpx
        from rowfrog import offline
        offline.install()

        async def one():
            start = time.monotonic()
            async with httpx.AsyncClient() as client:
                body = (await client.get("https://api.open-meteo.com/v1/forecast")).json()
            return body, time.monotonic() - start
        body, took = asyncio.run(one())
        assert body == {"slow": True} and took >= 0.2, (body, took)
        # The same handler for a sync client (usage counter, weather maps), also from inside a running loop.
        assert httpx.Client().get("https://api.rowfrog.com/usage").json() == {"slow": True}

        async def sync_inside_loop():
            return httpx.Client().get("https://api.rowfrog.com/usage").json()
        assert asyncio.run(sync_inside_loop()) == {"slow": True}
        print("ok")
    """, RW_TRANSPORT="ANSWERS:slow_answer")
    assert done.returncode == 0, done.stderr


def test_worker_processes_get_the_hooks_too(tmp_path):
    # The publisher builds clubs and lake views in "spawn" workers; they import the main script again.
    done = run(tmp_path, """
        import multiprocessing
        from rowfrog import offline
        offline.install()

        def in_worker(_):
            import httpx
            from rowfrog import api
            return api._now().isoformat(), httpx.Client().get("https://opendata.dwd.de/x").json()["host"]

        if __name__ == "__main__":
            with multiprocessing.get_context("spawn").Pool(1) as pool:
                print(pool.map(in_worker, [0])[0])
    """, RW_TRANSPORT="ANSWERS:answer", RW_FROZEN_NOW=FROZEN)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "('2026-11-22T04:05:00+00:00', 'opendata.dwd.de')"


def test_sample_data_never_goes_with_an_upload(tmp_path):
    done = run(tmp_path, """
        import publish_static
    """, RW_TRANSPORT="ANSWERS:answer", PUBLISH_UPLOAD="rclone copy x r2:y")
    assert done.returncode != 0
    assert "refusing to run with PUBLISH_UPLOAD" in done.stderr


def test_a_frozen_time_needs_its_offset(tmp_path):
    done = run(tmp_path, """
        from rowfrog import offline
        offline.install()
    """, RW_FROZEN_NOW="2026-11-22T04:05:00")
    assert done.returncode != 0
    assert "give the offset" in done.stderr
