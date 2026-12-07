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


def test_location_and_how_to_use_if_you_want_to():
    intro, _ = guide_script(get_format("location"), "Bravado Banshee", "GTA 6")
    assert intro == "In GTA 6, if you want to find the Bravado Banshee, here's exactly where to go."
    intro, _ = guide_script(get_format("location"), "The Broken Glider", "GTA 6")
    assert "find the broken glider" in intro.lower() and "the the" not in intro.lower()
    intro, _ = guide_script(get_format("location"), "Helicopter & Plane Locations in Mariana County", "GTA 6")
    assert intro.lower() == "in gta 6, here are the helicopter and plane locations in mariana county."
    intro, _ = guide_script(get_format("how_to"), "How To Register And Keep Stolen Cars", "GTA 6")
    assert intro.lower() == "in gta 6, if you want to register and keep stolen cars, here's how."
    intro, _ = guide_script(get_format("how_to"), "Stealing Cars", "GTA 6")
    assert intro.lower() == "in gta 6, here's a quick guide: stealing cars."


def test_secret_and_mission():
    intro, outro = guide_script(get_format("secret"), "Mysterious SOS messages", "GTA 6")
    assert intro.lower() == "in gta 6, there's a secret most players never find: mysterious sos messages."
    assert outro == "Follow for more GTA 6 secrets."
    intro, _ = guide_script(get_format("mission"), "Just a Scratch", "GTA 6")
    assert intro == "In GTA 6, here's how the Just a Scratch mission ends."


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
    assert intro == "In GTA 6, here's how the Alien UFO mission ends."
    intro, _ = guide_script(get_format("mission"), "Kingpin Bowling 100% Stealth Walkthrough", "GTA 6")
    assert intro == "In GTA 6, here's how the Kingpin Bowling mission ends."
