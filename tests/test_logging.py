import logging
import re

from app.journal import CROSS_LOGGER, STATUS_LOGGER
from app.main import configure_logging


def test_configure_logging_writes_date_and_price_to_file(tmp_path):
    log_file = tmp_path / "logs" / "bot.log"
    original_handlers = logging.root.handlers[:]
    original_level = logging.root.level
    try:
        configure_logging("INFO", str(log_file))
        logging.getLogger("test").info(
            "Toque de HVN detectado (alcista, 1h): precio 91250.00, "
            "cierre 2026-11-26 19:00 UTC"
        )
        for handler in logging.root.handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
    finally:
        for handler in logging.root.handlers:
            if handler not in original_handlers:
                handler.close()
        logging.root.handlers = original_handlers
        logging.root.setLevel(original_level)

    assert re.search(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", text)
    assert "Toque de HVN detectado" in text
    assert "precio 91250.00" in text


def restore_root_logger(original_handlers, original_level):
    for handler in logging.root.handlers:
        if handler not in original_handlers:
            handler.close()
    logging.root.handlers = original_handlers
    logging.root.setLevel(original_level)


def test_unwritable_log_dir_falls_back_to_console(tmp_path, caplog):
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    logs_dir.chmod(0o555)  # like a logs/ folder created by Docker as root
    original_handlers = logging.root.handlers[:]
    original_level = logging.root.level
    try:
        configure_logging("INFO", str(logs_dir / "bot.log"))
        warnings = [
            record for record in caplog.records
            if record.name == "app.main" and record.levelno == logging.WARNING
        ]
    finally:
        restore_root_logger(original_handlers, original_level)
        logs_dir.chmod(0o755)

    assert len(warnings) == 1


def test_configuring_logging_twice_writes_each_line_once(tmp_path):
    log_file = tmp_path / "bot.log"
    original_handlers = logging.root.handlers[:]
    original_level = logging.root.level
    try:
        configure_logging("INFO", str(log_file))
        configure_logging("INFO", str(log_file))
        logging.getLogger("test").info("una sola vez")
        for handler in logging.root.handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
    finally:
        restore_root_logger(original_handlers, original_level)

    assert text.count("una sola vez") == 1


def test_status_and_cross_logs_go_to_separate_files(tmp_path):
    bot_log, status_log, cross_log = (tmp_path / "logs" / name for name in ("bot.log", "status.log", "cruces.log"))
    dedicated = [logging.getLogger(name) for name in (STATUS_LOGGER, CROSS_LOGGER)]
    original_handlers = logging.root.handlers[:]
    original_level = logging.root.level
    try:
        configure_logging("INFO", str(bot_log), str(status_log), str(cross_log))
        logging.getLogger(STATUS_LOGGER).info("línea de estado")
        logging.getLogger(CROSS_LOGGER).info("línea de cruce")
        logging.getLogger("app.main").info("línea general")
        for logger in [logging.root, *dedicated]:
            for handler in logger.handlers:
                handler.flush()
        status_text, cross_text, bot_text = (
            path.read_text(encoding="utf-8") for path in (status_log, cross_log, bot_log)
        )
    finally:
        restore_root_logger(original_handlers, original_level)
        for logger in dedicated:
            for handler in logger.handlers:
                handler.close()
            logger.handlers = []

    assert re.search(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", status_text)
    assert "línea de estado" in status_text and "línea de cruce" not in status_text
    assert "línea de cruce" in cross_text and "línea de estado" not in cross_text
    assert "línea general" not in status_text + cross_text
    # bot.log keeps the full picture, as does the console.
    assert all(line in bot_text for line in ("línea de estado", "línea de cruce", "línea general"))


def test_telegram_token_in_request_urls_is_not_logged(tmp_path):
    log_file = tmp_path / "bot.log"
    original_handlers = logging.root.handlers[:]
    original_level = logging.root.level
    try:
        configure_logging("DEBUG", str(log_file))
        logging.getLogger("httpx").info("HTTP Request: POST https://api.telegram.org/bot123:SECRETO/getUpdates")
        for handler in logging.root.handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
    finally:
        restore_root_logger(original_handlers, original_level)

    assert "SECRETO" not in text
