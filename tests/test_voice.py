"""Guide voice-over: what is said, and how it is mixed in."""
from pathlib import Path

from clipharness.formats import get_format
from clipharness.models import Segment
from clipharness.render import RenderSpec, build_command, build_filtergraph
from clipharness.voice import VoiceLine, guide_script, place_lines, speakable


def test_what_if_intro_asks_the_question():
    intro, outro = guide_script(get_format("what_if"), "What Happens If You Go To The Vercetti Estate Early", "GTA 6")
    assert intro.lower() == "what happens if you go to the vercetti estate early in gta 6? let's find out."
    assert outro == "Follow for more GTA 6 what ifs."


def test_what_if_non_question_label():
    intro, _ = guide_script(get_format("what_if"), "I Freed The Polar Bear To See Where It Goes", "GTA 6")
    assert intro.lower().startswith("in gta 6: i freed the polar bear")


def test_location_and_how_to_lead_with_the_payoff():
    # 2026-12-07: Kokoro speaks slower than Piper; "In GTA 6, if you want to find..." took 7.5 s before the payoff.
    intro, _ = guide_script(get_format("location"), "Bravado Banshee", "GTA 6")
    assert intro == "Here's where to find the Bravado Banshee in GTA 6."
    intro, _ = guide_script(get_format("location"), "The Broken Glider", "GTA 6")
    assert "find the broken glider" in intro.lower() and "the the" not in intro.lower()
    intro, _ = guide_script(get_format("location"), "Dominic Toretto's Dodge Charger Daytona", "GTA 6")
    assert intro == "Here's where to find Dominic Toretto's Dodge Charger Daytona in GTA 6."
    intro, _ = guide_script(get_format("location"), "Helicopter & Plane Locations in Mariana County", "GTA 6")
    assert intro.lower() == "here are the helicopter and plane locations in mariana county in gta 6."
    intro, _ = guide_script(get_format("how_to"), "How To Register And Keep Stolen Cars", "GTA 6")
    assert intro.lower() == "here's how to register and keep stolen cars in gta 6."
    intro, _ = guide_script(get_format("how_to"), "Stealing Cars", "GTA 6")
    assert intro.lower() == "quick gta 6 guide: stealing cars."


def test_secret_and_mission():
    intro, outro = guide_script(get_format("secret"), "Mysterious SOS messages", "GTA 6")
    assert intro.lower() == "most gta 6 players never find this: mysterious sos messages."
    assert outro == "Follow for more GTA 6 secrets."
    intro, _ = guide_script(get_format("mission"), "Just a Scratch", "GTA 6")
    assert intro == "Here's how the Just a Scratch mission ends in GTA 6."


def test_speakable_reads_symbols():
    assert speakable("Cars & Bikes #1 / 100%") == "Cars and Bikes number 1 or 100 percent"


def test_place_lines_puts_intro_first_and_outro_last():
    lines = (VoiceLine(Path("i.wav"), 3.0, "intro", "start"), VoiceLine(Path("o.wav"), 2.0, "outro", "end"))
    placed = place_lines(lines, total=40.0)
    assert [(round(a, 2), round(b, 2)) for _, a, b in placed] == [(0.2, 3.2), (37.6, 39.6)]
    # A Short too short for both lines keeps only the intro.
    assert len(place_lines(lines, total=5.0)) == 1


def test_render_mixes_voice_over_ducked_game_audio():
    spec = RenderSpec(source=Path("s.mp4"), segments=(Segment(0, 30),), out_path=Path("o.mp4"),
                      voice=((Path("i.wav"), 0.2), (Path("o.wav"), 27.5)))
    graph = build_filtergraph(spec)
    assert "adelay=200:all=1" in graph and "adelay=27500:all=1" in graph
    assert "sidechaincompress" in graph          # game audio dips under the voice
    cmd = build_command(spec)
    assert cmd.count("-i") == 3 and "i.wav" in cmd and "o.wav" in cmd
    assert "[1:a]" in graph and "[2:a]" in graph


def test_render_without_voice_is_unchanged():
    spec = RenderSpec(source=Path("s.mp4"), segments=(Segment(0, 30),), out_path=Path("o.mp4"))
    assert "adelay" not in build_filtergraph(spec) and "sidechaincompress" not in build_filtergraph(spec)


def test_mission_line_uses_the_mission_name_only():
    intro, _ = guide_script(get_format("mission"), "Alien UFO Mission Guide", "GTA 6")
    assert intro == "Here's how the Alien UFO mission ends in GTA 6."
    intro, _ = guide_script(get_format("mission"), "Kingpin Bowling 100% Stealth Walkthrough", "GTA 6")
    assert intro == "Here's how the Kingpin Bowling mission ends in GTA 6."


# --- Kokoro engine (2026-12-07: more natural than Piper) ---------------------

def test_kokoro_is_picked_by_model_file_name(tmp_path):
    from clipharness.voice import is_kokoro
    assert is_kokoro(Path("assets/voices/kokoro/kokoro-v1.0.onnx"))
    assert not is_kokoro(Path("assets/voices/en_US-ryan-high.onnx"))
    assert not is_kokoro(None)


def test_kokoro_speed_mirrors_piper_length_scale():
    from clipharness.voice import kokoro_speed
    assert kokoro_speed(1.0) == 1.0
    assert round(kokoro_speed(0.92), 3) == 1.087     # Piper < 1 = faster; Kokoro > 1 = faster
    assert kokoro_speed(0.1) == 2.0 and kokoro_speed(10) == 0.5   # clamped to Kokoro's 0.5-2.0


def _fake_wav(out, seconds=1.0, rate=24000):
    import wave
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))


def test_synthesize_uses_kokoro(tmp_path, monkeypatch):
    import clipharness.voice as v
    model = tmp_path / "kokoro-v1.0.onnx"; model.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(v, "_speak_kokoro", lambda text, out, m, name, speed: (calls.append((name, speed)),
                                                                               _fake_wav(out, 2.0)))
    assert v.synthesize("hi", tmp_path / "o.wav", model, 0.92, voice_name="am_michael") == 2.0
    assert calls[0][0] == "am_michael" and round(calls[0][1], 3) == 1.087


def test_kokoro_failure_falls_back_to_piper(tmp_path, monkeypatch):
    import clipharness.voice as v
    model = tmp_path / "kokoro-v1.0.onnx"; model.write_bytes(b"x")
    piper = tmp_path / "ryan.onnx"; piper.write_bytes(b"x")
    def boom(*a): raise RuntimeError("broken")
    monkeypatch.setattr(v, "_speak_kokoro", boom)
    monkeypatch.setattr(v, "_speak_piper", lambda text, out, m, ls: _fake_wav(out, 1.5))
    assert v.synthesize("hi", tmp_path / "o.wav", model, 0.92, voice_name="am_michael", fallback_model=piper) == 1.5
