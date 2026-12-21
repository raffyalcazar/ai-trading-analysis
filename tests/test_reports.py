import re

from trading_analysis.reports import Block, render_chunks


def test_chunks_respect_limit_and_keep_pre_blocks_balanced():
    blocks = [
        Block(["<b>Header</b>"]),
        Block([f"ROW{i:03d} " + "x" * 40 for i in range(60)], pre=True),
        Block(["tail"]),
    ]
    chunks = render_chunks(blocks, limit=500)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 500
        assert chunk.count("<pre>") == chunk.count("</pre>")
    rows = re.findall(r"ROW\d{3}", "".join(chunks))
    assert rows == [f"ROW{i:03d}" for i in range(60)]
    assert chunks[0].startswith("<b>Header</b>")
    assert chunks[-1].endswith("tail")
