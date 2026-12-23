from unofficial_bambu_mcp import studio


def test_windows_config_footer(tmp_path, monkeypatch):
    monkeypatch.setenv("BAMBU_STUDIO_DATA", str(tmp_path))
    path = tmp_path / "BambuStudio.conf"
    config = '{"app":{"curr_bed_type":4}}'
    footer = "\r\n# MD5 checksum " + "aB" * 16
    for suffix in ("", footer, footer + "\r\n"):
        path.write_bytes((config + suffix).encode())
        assert studio.app_config() == {"app": {"curr_bed_type": 4}}
    for suffix in ("unexpected", footer[:-1], footer + "extra"):
        path.write_bytes((config + suffix).encode())
        assert studio.app_config() == {}
