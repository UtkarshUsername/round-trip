import json

from roundtrip.cli import main


def read_results(path):
    return json.loads((path / "results.json").read_text(encoding="utf-8"))


def test_report_tracks_losses_after_reopening_every_file(tmp_path, capsys):
    output = tmp_path / "original"
    assert main(["run", "--seed", "42", "--cases", "2", "--output", str(output)]) == 0
    assert "4 generated cases" in capsys.readouterr().out

    _, table, _, image = read_results(output)["cases"]
    assert any(
        difference["location"] == "Orders!B2"
        for difference in table["sources"]["xlsx"]["differences"]
    )
    assert not table["routes"]["xlsx>xlsx"]["final_differences"]
    assert not table["routes"]["xlsx>json>xlsx"]["final_differences"]
    csv = table["routes"]["xlsx>csv>xlsx"]
    assert not csv["steps"][1]["differences"]
    assert any(
        change["location"] == "Orders!B3" and change["feature"] == "cell.kind"
        for change in csv["final_differences"]
    )
    assert {change["feature"] for change in image["routes"]["png>webp>png"]["final_differences"]} == {
        "metadata.description",
    }
    assert {change["feature"] for change in image["routes"]["png>jpeg>png"]["final_differences"]} == {
        "metadata.description", "image.rgb", "image.alpha",
    }

    assert main(["show", str(output), table["id"], "--route", "xlsx>csv>xlsx"]) == 0
    assert "cell.kind at Orders!B3" in capsys.readouterr().out


def test_replay_uses_saved_seed_and_routes(tmp_path, capsys):
    original = tmp_path / "original"
    replay = tmp_path / "replay"
    assert main([
        "run", "--seed", "317", "--cases", "2", "--route", "png>webp>jpeg>png",
        "--output", str(original),
    ]) == 0
    case = read_results(original)["cases"][1]

    assert main(["replay", str(original), case["id"], "--output", str(replay)]) == 0
    assert capsys.readouterr().err == ""
    assert read_results(replay)["cases"] == [case]
