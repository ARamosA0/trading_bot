from app.state import BotState


def test_state_survives_a_restart(tmp_path):
    path = str(tmp_path / "data" / "state.json")
    state = BotState(path)
    assert (state.profile_start_ms, state.timeframe, state.signals) == (None, None, [])

    state.profile_start_ms = 1_793_865_600_000
    state.timeframe = "5m"
    state.signals.append({"direction": "COMPRA", "status": "pendiente"})
    state.save()

    restarted = BotState(path)
    assert restarted.profile_start_ms == 1_793_865_600_000
    assert restarted.timeframe == "5m"
    assert restarted.signals == [{"direction": "COMPRA", "status": "pendiente"}]


def test_unreadable_state_is_kept_as_backup_instead_of_overwritten(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"signals": [', encoding="utf-8")

    state = BotState(str(path))
    state.save()

    assert state.signals == []
    assert (tmp_path / "state.bak").read_text(encoding="utf-8") == '{"signals": ['


def test_unwritable_folder_does_not_stop_the_bot(tmp_path, caplog):
    folder = tmp_path / "data"
    folder.mkdir()
    folder.chmod(0o555)
    try:
        BotState(str(folder / "state.json")).save()
    finally:
        folder.chmod(0o755)

    assert "No se pudo guardar el estado" in caplog.text
