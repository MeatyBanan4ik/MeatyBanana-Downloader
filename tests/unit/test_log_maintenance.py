from pathlib import Path

from src.services.log_maintenance import trim_log_file


def test_trim_keeps_recent_tail_when_over_limit(tmp_path: Path) -> None:
    log = tmp_path / "bot.log"
    lines = [f"line-{index}\n".encode() for index in range(1000)]
    log.write_bytes(b"".join(lines))
    original_size = log.stat().st_size

    assert trim_log_file(log, max_bytes=1024) is True

    trimmed = log.read_bytes()
    assert log.stat().st_size < original_size
    assert log.stat().st_size <= 1024
    # Уцелел хвост, начало отброшено; файл начинается корректной строкой.
    assert trimmed.endswith(b"line-999\n")
    assert not trimmed.startswith(b"ne-")


def test_trim_preserves_inode_for_append_redirect(tmp_path: Path) -> None:
    log = tmp_path / "bot.log"
    log.write_bytes(b"x" * 4096)
    inode_before = log.stat().st_ino

    assert trim_log_file(log, max_bytes=1024) is True

    assert log.stat().st_ino == inode_before


def test_trim_noop_when_under_limit(tmp_path: Path) -> None:
    log = tmp_path / "bot.log"
    log.write_bytes(b"small\n")

    assert trim_log_file(log, max_bytes=1024) is False
    assert log.read_bytes() == b"small\n"


def test_trim_missing_file_is_safe(tmp_path: Path) -> None:
    assert trim_log_file(tmp_path / "absent.log", max_bytes=1024) is False
