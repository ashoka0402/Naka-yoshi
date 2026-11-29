"""Real Chromium + live API + real worklet smoke test. Synthetic mic, no acoustic claims.

Run the API and built web client first. Test records contain event codes, never
microphone audio, typed conversation, captions, or credentials.
"""

import argparse
import json
import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--transport", choices=["diagnostic", "livekit"], default="diagnostic")
    parser.add_argument("--report", default="artifacts/browser-smoke.json")
    parser.add_argument("--screenshot", default=None, help="Optional internal inspection only")
    args = parser.parse_args()
    report = {
        "kind": "synthetic_chromium_smoke",
        "acoustic_measurement": False,
        "browser_checks": [],
        "events": [],
        "external_requests": [],
    }
    started = time.monotonic()

    def passed(name):
        report["browser_checks"].append({"name": name, "passed": True})

    with sync_playwright() as p:
        executable = os.getenv("CHROMIUM_PATH") or shutil.which("chromium")
        try:
            browser = p.chromium.launch(
                executable_path=executable,
                args=[
                    "--no-sandbox",
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                ],
            )
        except Exception:
            report.update(passed=False, status="blocked", reason="browser_launch_unavailable")
            out = Path(args.report)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, indent=2) + "\n")
            raise SystemExit("Browser could not launch; no browser checks were executed.") from None
        report["browser_version"] = browser.version
        context = browser.new_context(
            viewport={"width": 1440, "height": 1100}, permissions=["microphone"]
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""
          window.__streams = []; window.__contexts = [];
          const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          navigator.mediaDevices.getUserMedia = async (...args) => {
            const value = await get(...args); window.__streams.push(value); return value;
          };
          const Original = window.AudioContext;
          window.AudioContext = class extends Original {
            constructor(...args) { super(...args); window.__contexts.push(this); }
          };
        """)

        def inspect_request(request):
            if urlparse(request.url).hostname not in {"localhost", "127.0.0.1"}:
                report["external_requests"].append(urlparse(request.url).hostname)

        page.on("request", inspect_request)

        def inspect_socket(ws):
            def receive(value):
                if not isinstance(value, str):
                    return
                event = json.loads(value)
                if event.get("type", "").startswith("output."):
                    report["events"].append(
                        {
                            "ms": round((time.monotonic() - started) * 1000),
                            "type": event["type"],
                            "speaker": event.get("payload", {}).get("speaker"),
                            "reason": event.get("payload", {}).get("reason"),
                        }
                    )

            ws.on("framereceived", receive)

        page.on("websocket", inspect_socket)
        try:
            page.goto(args.url)
            page.get_by_label("Audio transport").select_option(args.transport)
            expect(page.get_by_role("link", name="Nakayoshi home")).to_be_visible()
            expect(page.locator(".seat h2")).to_have_text(
                ["Kaito", "Shin", "Yuki", "Sakura", "You"]
            )
            page.get_by_label("Experimental mic interruptions").uncheck()
            page.get_by_role("button", name="Join the room").click()
            expect(page.get_by_role("button", name="Mute mic", exact=True)).to_be_visible(
                timeout=10000
            )
            expect(page.locator(".seat h2")).to_have_text(
                ["Kaito", "Shin", "Yuki", "Sakura", "You"]
            )
            assert page.evaluate("window.__streams.length") == 1
            assert page.evaluate("window.__contexts.length") == 1
            assert page.locator("audio").count() == 0
            passed("join_with_one_capture_and_one_managed_audio_graph")

            click_at = time.perf_counter()
            page.get_by_role("button", name="Play Kaito’s test").click()
            expect(page.get_by_test_id("seat-mira")).to_have_class(
                re.compile("speaking"), timeout=5000
            )
            report["fixture_click_to_speaking_ui_ms"] = round(
                (time.perf_counter() - click_at) * 1000
            )
            page.get_by_role("button", name="Stop reply").click()
            expect(page.locator(".seat.speaking")).to_have_count(0)
            page.wait_for_timeout(1100)
            expect(page.locator(".seat.speaking")).to_have_count(0)
            passed("stop_during_playback_does_not_restart_old_reply")

            page.get_by_label("Typed turn for routing test").fill(
                "Wait, Shin, it was the introduction."
            )
            page.get_by_role("button", name="Send typed test turn").click()
            expect(page.get_by_test_id("seat-kabir")).to_have_class(
                re.compile("speaking"), timeout=5000
            )
            complete = ".bubble.uncertain" if args.transport == "livekit" else ".bubble.heard"
            expect(page.locator(complete)).to_have_count(1, timeout=16000)
            passed("named_handoff_and_actual_worklet_drain_complete")

            page.get_by_role("button", name="All four · Yuki first").click()
            expect(page.get_by_test_id("seat-anya")).to_have_class(
                re.compile("speaking"), timeout=5000
            )
            grants_before = sum(event["type"] == "output.grant" for event in report["events"])
            page.get_by_role("button", name="Stop reply").click()
            page.wait_for_timeout(1100)
            assert (
                sum(event["type"] == "output.grant" for event in report["events"]) == grants_before
            )
            expect(page.locator(".seat.speaking")).to_have_count(0)
            passed("stop_clears_all_remaining_invited_friends")

            page.get_by_role("button", name="Mute mic", exact=True).click()
            assert page.evaluate("window.__streams[0].getAudioTracks()[0].enabled") is False
            page.get_by_role("button", name="Unmute", exact=True).click()
            assert page.evaluate("window.__streams[0].getAudioTracks()[0].enabled") is True
            passed("mic_mute_controls_the_original_capture_track")

            if args.screenshot:
                Path(args.screenshot).parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=args.screenshot, full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert page.locator(".seat").count() == 5
            passed("five_seat_responsive_layout_has_no_horizontal_overflow")

            page.get_by_role("button", name="Leave", exact=True).click()
            expect(page.get_by_role("button", name="Join the room")).to_be_visible()
            assert page.evaluate(
                "window.__streams[0].getTracks().every(t => t.readyState === 'ended')"
            )
            page.wait_for_function("window.__contexts[0].state === 'closed'")
            passed("leave_releases_mic_and_audio_context")

            page.get_by_role("button", name="Join the room").click()
            expect(page.get_by_role("button", name="Mute mic", exact=True)).to_be_visible(
                timeout=10000
            )
            expect(page.locator(".bubble")).to_have_count(0)
            assert page.evaluate("window.__streams.length") == 2
            page.get_by_role("button", name="Leave", exact=True).click()
            passed("rejoin_creates_fresh_room_without_replaying_history")

            assert not report["external_requests"]
            passed("browser_made_no_external_requests")
            assert not errors, errors
            passed("no_browser_javascript_errors")
            report["passed"] = True
        finally:
            report["javascript_errors"] = errors
            report["duration_ms"] = round((time.monotonic() - started) * 1000)
            out = Path(args.report)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, indent=2) + "\n")
            context.close()
            browser.close()
    print(
        json.dumps(
            {
                "passed": True,
                "browser_checks": len(report["browser_checks"]),
                "report": args.report,
                "duration_ms": report["duration_ms"],
            }
        )
    )


if __name__ == "__main__":
    main()
