from daras_ai_v2 import website_files


def test_a_website_without_a_folder_lists_no_files(monkeypatch):
    def fail():
        raise AssertionError("an empty folder must not list the bucket")

    monkeypatch.setattr(website_files, "_bucket", fail)

    assert list(website_files.list_dir_files("")) == []
    assert website_files.list_site_files("") == []
    assert website_files.get_dir_fingerprint("") == set()
    assert website_files.get_website_changes("", "") == ""
