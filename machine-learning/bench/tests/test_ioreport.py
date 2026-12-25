from nsfwbench.ioreport import open_reader


def test_missing_library_is_unavailable_not_an_error():
    reader, reason = open_reader(library="/nonexistent/libIOReport.dylib")
    assert reader is None and "libIOReport" in reason
