from openpyxl import Workbook

from app.services.parsing import assign_column, is_review_export, parse_table, preview_table, restored_membership
from app.services.views import brand_name


def test_csv_with_header_and_invalid_url(tmp_path) -> None:
    path = tmp_path / "ads.csv"
    path.write_text(
        "campaign,url\nspring,https://www.youtube.com/watch?v=dQw4w9WgXcQ\nfall,notaurl\n",
        encoding="utf-8",
    )
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert result.truncated is False
    assert len(result.assets) == 2
    assert result.assets[0].platform == "youtube"
    assert result.assets[0].retrieval_status == "PENDING"
    assert result.assets[0].source_columns == {"campaign": "spring"}
    assert result.assets[1].retrieval_status == "UNSUPPORTED"


def test_csv_without_header(tmp_path) -> None:
    path = tmp_path / "urls.csv"
    path.write_text("https://cdn.example/a_video.mp4\nhttps://example.com/a.jpg\n", encoding="utf-8")
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert [asset.platform for asset in result.assets] == ["adclarity", "generic"]
    assert result.assets[0].row_index == 1


def test_truncation_and_xlsx(tmp_path) -> None:
    path = tmp_path / "book.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["link", "market"])
    sheet.append(["https://example.com/1.jpg", "US"])
    sheet.append(["https://example.com/2.jpg", "SG"])
    sheet.append(["https://example.com/3.jpg", "VN"])
    workbook.save(path)
    result = parse_table(path, max_assets=2, extra_hosts=set())
    assert result.truncated is True
    assert len(result.assets) == 2
    assert result.warning is not None
    assert result.assets[0].source_columns["market"] == "US"


def test_supplier_url_and_brand_are_the_defaults(tmp_path) -> None:
    path = tmp_path / "ads.csv"
    path.write_text(
        "url,CREATIVE_URL_SUPPLIER,BRAND\n"
        "https://example.com/ignore.jpg,https://example.com/keep.jpg,Nike\n",
        encoding="utf-8",
    )
    preview = preview_table(path)
    assert preview.headers == ["url", "CREATIVE_URL_SUPPLIER", "BRAND"]
    assert preview.url_column == "CREATIVE_URL_SUPPLIER"
    assert preview.brand_column == "BRAND"
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert result.assets[0].source_url == "https://example.com/keep.jpg"
    assert result.assets[0].source_columns["BRAND"] == "Nike"
    chosen = parse_table(path, max_assets=10, extra_hosts=set(), url_column="url", brand_column="BRAND")
    assert chosen.assets[0].source_url == "https://example.com/ignore.jpg"


def test_empty_file(tmp_path) -> None:
    path = tmp_path / "empty.csv"
    path.write_text("url\n", encoding="utf-8")
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert result.assets == []
    assert result.warning == "No URLs found"


def test_isfaulty_column_marks_the_row(tmp_path) -> None:
    path = tmp_path / "ads.csv"
    path.write_text(
        "url,isFaulty,advertiser_name,creative_landingpage_url\n"
        "https://example.com/a.jpg,TRUE,Omo,https://example.com/land\n"
        "https://example.com/b.jpg,no,Tide,https://example.com/other\n",
        encoding="utf-8",
    )
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert result.assets[0].faulty is True
    assert result.assets[0].source_columns["advertiser_name"] == "Omo"
    assert result.assets[1].faulty is False


def test_restored_membership_keeps_saved_groups_and_leaves_the_rest() -> None:
    assert restored_membership({"group_name": "Nike · 1", "assignment_source": "auto"}, review=True) == (
        "Nike · 1",
        "manual",
        False,
    )
    assert restored_membership({"group_name": "", "assignment_source": "manual"}, review=True) == (None, "manual", False)
    assert restored_membership({"group_name": "", "assignment_source": "none"}, review=True) == (None, "none", False)
    assert restored_membership({"group_name": "A", "irrelevant": "true"}, review=True)[2] is True
    assert restored_membership({"group_name": "A"}, review=False) == (None, "none", False)
    assert is_review_export(["source_url", "group_name", "isFaulty"]) is True
    assert is_review_export(["url", "group_name"]) is False


def test_review_export_xlsx_restores_decisions(tmp_path) -> None:
    path = tmp_path / "review.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["source_url", "group_name", "isFaulty", "assignment_source", "irrelevant", "brand", "creative_url_supplier"])
    sheet.append(["https://example.com/a.jpg", "Nike · 1", "FALSE", "auto", "false", "Nike", "https://example.com/a.jpg"])
    sheet.append(["https://example.com/b.jpg", "", "TRUE", "manual", "true", "Nike", "https://example.com/b.jpg"])
    sheet.append(["https://example.com/c.jpg", "", "FALSE", "none", "false", "Nike", "https://example.com/c.jpg"])
    workbook.save(path)
    preview = preview_table(path)
    assert preview.resumes is True
    assert preview.url_column == "creative_url_supplier"
    assert preview.brand_column == "brand"
    result = parse_table(
        path,
        max_assets=10,
        extra_hosts=set(),
        url_column=preview.url_column,
        brand_column=preview.brand_column,
    )
    assert [(asset.group_name, asset.assignment_source, asset.faulty, asset.irrelevant) for asset in result.assets] == [
        ("Nike · 1", "manual", False, False),
        (None, "manual", True, True),
        (None, "none", False, False),
    ]
    assert result.assets[0].source_url == "https://example.com/a.jpg"
    assert result.assets[0].source_columns["brand"] == "Nike"


def test_review_export_json_restores_decisions(tmp_path) -> None:
    path = tmp_path / "review.json"
    path.write_text(
        "["
        '{"source_url":"https://example.com/a.jpg","group_name":"Group 1","isFaulty":"FALSE","assignment_source":"manual","irrelevant":false,"campaign":"spring"},'
        '{"source_url":"https://example.com/b.jpg","group_name":null,"isFaulty":"TRUE","assignment_source":"none","irrelevant":false,"campaign":"fall"}'
        "]",
        encoding="utf-8",
    )
    preview = preview_table(path)
    assert preview.resumes is True
    assert preview.url_column == "source_url"
    result = parse_table(path, max_assets=10, extra_hosts=set(), url_column="source_url")
    assert result.assets[0].group_name == "Group 1"
    assert result.assets[0].assignment_source == "manual"
    assert result.assets[0].faulty is False
    assert result.assets[0].source_columns["campaign"] == "spring"
    assert result.assets[1].group_name is None
    assert result.assets[1].assignment_source == "none"
    assert result.assets[1].faulty is True


def test_plain_group_name_column_is_not_a_saved_review(tmp_path) -> None:
    path = tmp_path / "ads.csv"
    path.write_text("url,group_name\nhttps://example.com/a.jpg,Team\n", encoding="utf-8")
    preview = preview_table(path)
    assert preview.resumes is False
    result = parse_table(path, max_assets=10, extra_hosts=set())
    assert result.assets[0].group_name is None
    assert result.assets[0].assignment_source == "none"
    assert result.assets[0].source_columns["group_name"] == "Team"


def test_assign_brand_matches_the_header_ignoring_case() -> None:
    updated = assign_column({"BRAND": "Tide", "campaign": "spring"}, "brand", "Ariel")
    assert updated["BRAND"] == "Ariel"
    assert updated["campaign"] == "spring"
    assert brand_name(updated, "brand") == "Ariel"
    assert brand_name({}, None) == "All"
    assert brand_name({}, "brand") == "No brand"
