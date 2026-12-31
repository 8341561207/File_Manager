
"""Tests for CSV and XLSX file extraction."""

import io
import threading
from datetime import datetime

import pytest
from openpyxl import Workbook
from openpyxl.worksheet.table import Table, TableStyleInfo

from backend.validation import extractor
from backend.validation.extractor import (
    FileExtractionError,
    extract_file_data,
)


def create_xlsx(headers, rows=None):
    """Create an in-memory XLSX file for testing."""
    workbook = Workbook()
    worksheet = workbook.active

    worksheet.append(headers)

    for row in rows or []:
        worksheet.append(row)

    file_buffer = io.BytesIO()
    workbook.save(file_buffer)
    workbook.close()

    return file_buffer.getvalue()


@pytest.mark.asyncio
async def test_extract_valid_csv():
    content = b"Name,Age,Salary\nReyyi,23,25000\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
        {"name": "Salary", "position": 2},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
        "Salary": "25000",
    }


@pytest.mark.asyncio
async def test_extract_valid_xlsx():
    content = create_xlsx(
        ["Name", "Age"],
        [["Reyyi", 23]],
    )

    result = await extract_file_data(content, ".xlsx")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": 23,
    }


@pytest.mark.asyncio
async def test_extract_csv_with_empty_column():
    content = b"Name,Age,Salary\nReyyi,,\n"

    result = await extract_file_data(content, ".csv")

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": None,
        "Salary": None,
    }


@pytest.mark.asyncio
async def test_extract_csv_skips_blank_rows():
    content = b"Name,Age\n,\nReyyi,23\n"

    result = await extract_file_data(content, ".csv")

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
    }


@pytest.mark.asyncio
async def test_extract_rejects_empty_file():
    with pytest.raises(FileExtractionError, match="empty"):
        await extract_file_data(b"", ".csv")


@pytest.mark.asyncio
async def test_extract_excludes_empty_header_column_with_diagnostic():
    content = b",Age,Salary\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Age", "position": 0},
        {"name": "Salary", "position": 1},
    ]
    assert result["diagnostics"]["excluded_columns"] == [{
        "source_column": 1,
        "original_header": [""],
        "reason": "entirely_empty_column",
    }]


@pytest.mark.asyncio
async def test_extract_disambiguates_duplicate_headers_and_preserves_originals():
    content = b"Name,Age,Name\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
        {"name": "Name [2]", "position": 2},
    ]
    assert result["diagnostics"]["original_headers"] == [["Name", "Age", "Name"]]
    assert "Duplicate header" in result["diagnostics"]["warnings"][0]


@pytest.mark.asyncio
async def test_extract_rejects_unsupported_format():
    with pytest.raises(FileExtractionError, match="Unsupported file format"):
        await extract_file_data(b"some data", ".txt")


@pytest.mark.asyncio
async def test_extract_semicolon_separated_csv():
    content = b"Name;Age\nReyyi;23\n"

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Name", "position": 0},
        {"name": "Age", "position": 1},
    ]

    assert result["sample_values"] == {
        "Name": "Reyyi",
        "Age": "23",
    }


@pytest.mark.asyncio
async def test_extracts_metadata_and_total_count_before_header():
    content = (
        b"ACME Company\n"
        b"Report generated 2026-12-29\n"
        b"Total Records,2\n"
        b"\n"
        b"ID,Name\n"
        b"00123,Ada\n"
        b"00456,Grace\n"
    )

    result = await extract_file_data(content, ".csv", filename="ACME_report.csv")

    assert result["extraction_status"] == "warnings"
    assert result["columns"] == [
        {"name": "ID", "position": 0},
        {"name": "Name", "position": 1},
    ]
    assert result["records"] == [
        {"ID": "00123", "Name": "Ada"},
        {"ID": "00456", "Name": "Grace"},
    ]
    assert result["diagnostics"]["original_filename"] == "ACME_report.csv"
    assert result["diagnostics"]["detected_header_rows"] == [5]
    assert result["diagnostics"]["record_row_numbers"] == [6, 7]
    assert any(
        item["reason"] == "metadata_before_header"
        for item in result["diagnostics"]["ignored_rows"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prefix", "header_row", "status"),
    [
        ("", 1, "clean"),
        ("Report\n\n", 3, "warnings"),
    ],
)
async def test_detects_headers_at_different_rows(prefix, header_row, status):
    content = f"{prefix}Code,Value\n001,one\n002,two\n".encode()

    result = await extract_file_data(content, ".csv")

    assert result["extraction_status"] == status
    assert result["diagnostics"]["detected_header_rows"] == [header_row]
    assert result["records"][0]["Code"] == "001"


@pytest.mark.asyncio
async def test_configured_header_rows_resolve_late_header_candidate():
    content = b"Company\nTitle\nDate\n\n\nCode,Value\n001,one\n002,two\n"

    result = await extract_file_data(content, ".csv", header_rows=(6,))

    assert result["diagnostics"]["detected_header_rows"] == [6]
    assert result["records"][0] == {"Code": "001", "Value": "one"}


@pytest.mark.asyncio
async def test_flattens_grouped_multirow_csv_header():
    content = (
        b"Employee,Employee,Salary\n"
        b"ID,Name,Monthly\n"
        b"001,Ada,100\n"
        b"002,Grace,200\n"
    )

    result = await extract_file_data(content, ".csv")

    assert result["columns"] == [
        {"name": "Employee ID", "position": 0},
        {"name": "Employee Name", "position": 1},
        {"name": "Salary Monthly", "position": 2},
    ]
    assert result["diagnostics"]["detected_header_rows"] == [1, 2]
    assert result["records"][0]["Employee ID"] == "001"


@pytest.mark.asyncio
async def test_normalizes_linebreaks_and_preserves_raw_header_names():
    content = b'"First\nName",Age\nAda,23\nGrace,34\n'

    result = await extract_file_data(content, ".csv", header_rows=(1,))

    assert result["columns"][0]["name"] == "First Name"
    assert result["diagnostics"]["original_headers"] == [["First\nName", "Age"]]


@pytest.mark.asyncio
async def test_preserves_repeated_headers_as_diagnostics_not_records():
    content = b"ID,Name\n1,Ada\nID,Name\n2,Grace\n"

    result = await extract_file_data(content, ".csv")

    assert result["records"] == [
        {"ID": "1", "Name": "Ada"},
        {"ID": "2", "Name": "Grace"},
    ]
    assert {
        (item["row_number"], item["reason"])
        for item in result["diagnostics"]["ignored_rows"]
    } == {(3, "repeated_header")}


@pytest.mark.asyncio
async def test_does_not_remove_legitimate_total_record_or_duplicate_records():
    content = (
        b"ID,Name,Amount\n"
        b"1,Total,10\n"
        b"1,Total,10\n"
        b"2,Ada,20\n"
    )

    result = await extract_file_data(content, ".csv")

    assert result["total_records"] == 3
    assert result["records"][0] == result["records"][1]
    assert result["records"][0]["Name"] == "Total"


@pytest.mark.asyncio
async def test_excludes_terminal_subtotal_only_with_structural_evidence():
    content = b"ID,Name,Amount\n1,Ada,10\n2,Grace,20\n\nSubtotal,,30\n"

    result = await extract_file_data(content, ".csv")

    assert result["total_records"] == 2
    assert any(
        item["reason"] == "terminal_sparse_aggregate_summary"
        for item in result["diagnostics"]["ignored_rows"]
    )


@pytest.mark.asyncio
async def test_trailing_footer_outside_table_is_reported():
    content = b"ID,Name\n1,Ada\n\n,,Generated by ACME\n"

    result = await extract_file_data(content, ".csv")

    assert result["records"] == [{"ID": "1", "Name": "Ada"}]
    assert any(
        item["reason"] == "footer_outside_table_bounds"
        for item in result["diagnostics"]["ignored_rows"]
    )


@pytest.mark.asyncio
async def test_explicit_footer_note_after_blank_is_ignored_with_reason():
    content = b"ID,Name\n1,Ada\n\nGenerated by ACME\n"

    result = await extract_file_data(content, ".csv")

    assert result["records"] == [{"ID": "1", "Name": "Ada"}]
    assert any(
        item["reason"] == "explicit_footer_note"
        for item in result["diagnostics"]["ignored_rows"]
    )


@pytest.mark.asyncio
async def test_sparse_row_after_blank_is_ambiguous_not_silently_extracted():
    content = b"ID,Name\n1,Ada\n\n2\n"

    result = await extract_file_data(content, ".csv")

    assert result["extraction_status"] == "ambiguous"
    assert "partial business record" in result["diagnostics"]["warnings"][0]
    assert result["records"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("delimiter", "encoded"),
    [
        (";", "Name;Age\nAda;23\n"),
        ("\t", "Name\tAge\nAda\t23\n"),
        ("|", "Name|Age\nAda|23\n"),
    ],
)
async def test_detects_supported_delimiters(delimiter, encoded):
    result = await extract_file_data(encoded.encode(), ".csv")

    assert result["records"] == [{"Name": "Ada", "Age": "23"}]


@pytest.mark.asyncio
async def test_supports_bom_quoted_delimiters_and_embedded_newlines():
    content = "\ufeffName,Description\nAda,\"first line,\nsecond line\"\n".encode("utf-8")

    result = await extract_file_data(content, ".csv")

    assert result["records"] == [{
        "Name": "Ada",
        "Description": "first line,\nsecond line",
    }]
    assert result["diagnostics"]["record_row_numbers"] == [2]


@pytest.mark.asyncio
async def test_warns_on_cp1252_and_preserves_unicode():
    result = await extract_file_data(
        b"Name,City\nAndre\xe9,Montr\xe9al\n",
        ".csv",
    )

    assert result["records"] == [{"Name": "Andreé", "City": "Montré al".replace(" ", "")}]
    assert any("Windows-1252" in warning for warning in result["diagnostics"]["warnings"])


@pytest.mark.asyncio
async def test_inconsistent_field_counts_return_ambiguous_diagnostics():
    result = await extract_file_data(
        b"ID,Name\n1,Ada\n2,Grace,unexpected\n",
        ".csv",
    )

    assert result["extraction_status"] == "ambiguous"
    assert result["diagnostics"]["ambiguous"] is True
    assert any(
        "data but no header" in candidate["reason"]
        for candidate in result["diagnostics"]["candidates"]
    )


@pytest.mark.asyncio
async def test_ambiguous_text_only_header_requires_explicit_header_choice():
    result = await extract_file_data(
        b"Alpha,Beta\nGamma,Delta\nEpsilon,Zeta\n",
        ".csv",
    )

    assert result["extraction_status"] == "ambiguous"
    assert len(result["diagnostics"]["candidates"]) >= 2


@pytest.mark.asyncio
async def test_detects_merged_excel_headers_and_preserves_values():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Employees"
    worksheet.merge_cells("A1:B1")
    worksheet["A1"] = "Employee"
    worksheet["C1"] = "Salary"
    worksheet.append(["ID", "Name", "Monthly"])
    worksheet.append(["001", "Ada", 100])
    worksheet.append(["002", "Grace", 200])
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()

    result = await extract_file_data(output.getvalue(), ".xlsx")

    assert result["columns"] == [
        {"name": "Employee ID", "position": 0},
        {"name": "Employee Name", "position": 1},
        {"name": "Salary Monthly", "position": 2},
    ]
    assert result["records"][0]["Employee ID"] == "001"
    assert result["diagnostics"]["selected_sheet"] == "Employees"


@pytest.mark.asyncio
async def test_multiple_excel_sheets_are_ambiguous_and_explicit_selection_works():
    workbook = Workbook()
    first = workbook.active
    first.title = "Visible"
    first.append(["ID", "Name"])
    first.append(["1", "Ada"])
    second = workbook.create_sheet("Hidden")
    second.sheet_state = "hidden"
    second.append(["ID", "Name"])
    second.append(["2", "Grace"])
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    content = output.getvalue()

    ambiguous = await extract_file_data(content, ".xlsx")
    selected = await extract_file_data(content, ".xlsx", sheet_name="Visible")

    assert ambiguous["extraction_status"] == "ambiguous"
    assert {item["sheet_name"] for item in ambiguous["diagnostics"]["candidates"]} == {
        "Visible",
        "Hidden",
    }
    assert ambiguous["diagnostics"]["worksheet_states"]["Hidden"] == "hidden"
    assert selected["diagnostics"]["selected_sheet"] == "Visible"


@pytest.mark.asyncio
async def test_hidden_only_worksheet_requires_explicit_selection():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Hidden"
    workbook.create_sheet("Visible")
    worksheet.sheet_state = "veryHidden"
    worksheet.append(["ID", "Name"])
    worksheet.append(["1", "Ada"])
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()

    content = output.getvalue()
    ambiguous = await extract_file_data(content, ".xlsx")
    selected = await extract_file_data(content, ".xlsx", sheet_name="Hidden")

    assert ambiguous["extraction_status"] == "ambiguous"
    assert selected["records"] == [{"ID": "1", "Name": "Ada"}]


@pytest.mark.asyncio
async def test_named_excel_tables_are_reported_and_multiple_are_ambiguous():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["ID", "Name", None, "Code", "Value"])
    worksheet.append(["1", "Ada", None, "A", 10])
    worksheet.append(["2", "Grace", None, "B", 20])
    first_table = Table(displayName="People", ref="A1:B3")
    first_table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2")
    second_table = Table(displayName="Metrics", ref="D1:E3")
    second_table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2")
    worksheet.add_table(first_table)
    worksheet.add_table(second_table)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()

    result = await extract_file_data(output.getvalue(), ".xlsx")
    selected = await extract_file_data(
        output.getvalue(),
        ".xlsx",
        sheet_name="Sheet",
        table_name="People",
    )

    assert result["extraction_status"] == "ambiguous"
    assert {item["table_name"] for item in result["diagnostics"]["candidates"]} >= {
        "People",
        "Metrics",
    }
    assert selected["records"][0] == {"ID": "1", "Name": "Ada"}


@pytest.mark.asyncio
async def test_side_by_side_excel_tables_without_named_tables_are_ambiguous():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["ID", "Name", None, "Code", "Value"])
    worksheet.append(["1", "Ada", None, "A", 10])
    worksheet.append(["2", "Grace", None, "B", 20])
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()

    result = await extract_file_data(output.getvalue(), ".xlsx")

    assert result["extraction_status"] == "ambiguous"
    assert "side-by-side tables" in result["diagnostics"]["warnings"][0]
    assert result["records"] == []


@pytest.mark.asyncio
async def test_separate_plausible_csv_tables_are_not_combined():
    content = (
        b"ID,Name\n"
        b"1,Ada\n"
        b"2,Grace\n"
        b"\n"
        b"Code,Value\n"
        b"A,10\n"
        b"B,20\n"
    )

    result = await extract_file_data(content, ".csv")

    assert result["extraction_status"] == "ambiguous"
    assert "separate plausible table section" in result["diagnostics"]["warnings"][0]
    assert result["records"] == []


@pytest.mark.asyncio
async def test_preserves_excel_dates_leading_zero_formats_and_formula_diagnostics():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["ID", "Date", "Formula", "Masked ID"])
    worksheet.append(["00123", datetime(2025, 1, 2), "=1+2", 123])
    worksheet["D2"].number_format = "00000"
    worksheet.row_dimensions[2].hidden = True
    worksheet.column_dimensions["C"].hidden = True
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()

    result = await extract_file_data(output.getvalue(), ".xlsx")

    assert result["records"] == [{
        "ID": "00123",
        "Date": "2025-01-02T00:00:00",
        "Formula": None,
        "Masked ID": "00123",
    }]
    assert any("no cached result" in warning for warning in result["diagnostics"]["warnings"])
    assert any("Hidden worksheet row" in warning for warning in result["diagnostics"]["warnings"])
    assert any("Hidden worksheet column" in warning for warning in result["diagnostics"]["warnings"])


@pytest.mark.asyncio
async def test_enforces_source_size_limit(monkeypatch):
    monkeypatch.setattr(extractor, "MAX_SOURCE_BYTES", 2)

    with pytest.raises(FileExtractionError, match="extraction limit"):
        await extract_file_data(b"123", ".csv")


@pytest.mark.asyncio
async def test_enforces_expanded_xlsx_size_limit(monkeypatch):
    monkeypatch.setattr(extractor, "MAX_XLSX_EXPANDED_BYTES", 1)

    with pytest.raises(FileExtractionError, match="expanded content"):
        await extract_file_data(create_xlsx(["ID"], [["1"]]), ".xlsx")


@pytest.mark.asyncio
async def test_extract_rejects_invalid_xlsx():
    with pytest.raises(FileExtractionError, match="Unable to read XLSX"):
        await extract_file_data(b"not an excel file", ".xlsx")


@pytest.mark.asyncio
async def test_csv_parser_runs_in_worker_thread(monkeypatch):
    loop_thread_id = threading.get_ident()
    parser_thread_ids = []

    def parser(_content):
        parser_thread_ids.append(threading.get_ident())
        return {"columns": [], "records": [], "total_records": 0}

    monkeypatch.setattr(extractor, "_extract_csv", parser)

    result = await extract_file_data(b"header\n", ".csv")

    assert result["records"] == []
    assert parser_thread_ids[0] != loop_thread_id


@pytest.mark.asyncio
async def test_csv_parser_worker_exception_is_propagated(monkeypatch):
    def parser(_content):
        raise FileExtractionError("worker parse failed")

    monkeypatch.setattr(extractor, "_extract_csv", parser)

    with pytest.raises(FileExtractionError, match="worker parse failed"):
        await extract_file_data(b"header\n", ".csv")


@pytest.mark.asyncio
async def test_extracts_late_table_after_narrow_metadata_blocks():
    payload = (
        "MK Monthly Customer Report\n"
        "Confidential\n"
        "\n"
        "Report period,December 2026\n"
        "Prepared by,MK Operations\n"
        "\n"
        "Total rows expected,3\n"
        "Currency,INR\n"
        "\n"
        "Customer_ID,Customer_Name,Spend\n"
        "000401,Nila Bose,1250.50\n"
        "000402,Dev Malhotra,980.00\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_04_metadata_header_row10.csv")

    assert [col["name"] for col in result["columns"]] == [
        "Customer_ID",
        "Customer_Name",
        "Spend",
    ]
    assert result["total_records"] == 2
    assert result["records"] == [
        {"Customer_ID": "000401", "Customer_Name": "Nila Bose", "Spend": "1250.50"},
        {"Customer_ID": "000402", "Customer_Name": "Dev Malhotra", "Spend": "980.00"},
    ]


@pytest.mark.asyncio
async def test_extracts_records_with_blank_rows_summary_and_footer_notes():
    payload = (
        "Customer_ID,Customer_Name,Amount\n"
        "\n"
        "000601,Aarav Sharma,1200\n"
        "000602,Diya Patel,1500\n"
        "\n"
        "000603,Total,2700\n"
        "Grand Total,,5400\n"
        "Report generated by MK team\n"
        "End of Report\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_06_blank_summary_footer_rows.csv")

    assert [col["name"] for col in result["columns"]] == [
        "Customer_ID",
        "Customer_Name",
        "Amount",
    ]
    assert result["total_records"] == 3
    assert result["records"] == [
        {"Customer_ID": "000601", "Customer_Name": "Aarav Sharma", "Amount": "1200"},
        {"Customer_ID": "000602", "Customer_Name": "Diya Patel", "Amount": "1500"},
        {"Customer_ID": "000603", "Customer_Name": "Total", "Amount": "2700"},
    ]


@pytest.mark.asyncio
async def test_duplicate_headers_with_data_do_not_merge_first_record_into_header():
    payload = (
        "Customer_ID,Name,Name,City\n"
        "001201,Aarav,Sharma,Hyderabad\n"
        "001202,Diya,Patel,Pune\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_12_duplicate_headers.csv")

    assert result["extraction_status"] == "warnings"
    assert [col["name"] for col in result["columns"]] == [
        "Customer_ID",
        "Name",
        "Name [2]",
        "City",
    ]
    assert result["diagnostics"]["detected_header_rows"] == [1]
    assert result["total_records"] == 2
    assert result["records"] == [
        {"Customer_ID": "001201", "Name": "Aarav", "Name [2]": "Sharma", "City": "Hyderabad"},
        {"Customer_ID": "001202", "Name": "Diya", "Name [2]": "Patel", "City": "Pune"},
    ]
    assert any("Duplicate header 'Name'" in warning for warning in result["diagnostics"]["warnings"])


@pytest.mark.asyncio
async def test_blank_header_with_data_returns_ambiguous_instead_of_promoting_first_record():
    payload = (
        "Customer_ID,,Phone,City\n"
        "001301,Aarav Sharma,9876500701,Hyderabad\n"
        "001302,Diya Patel,9876500702,Pune\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_13_blank_header_with_data.csv")

    assert result["extraction_status"] == "ambiguous"
    assert result["records"] == []
    assert "Column B has data but no header." in result["diagnostics"]["warnings"]
    assert result["diagnostics"]["candidates"][0]["header_rows"] == [1]
    assert result["diagnostics"]["candidates"][0]["columns"] == [
        "Customer_ID",
        "",
        "Phone",
        "City",
    ]


@pytest.mark.asyncio
async def test_two_titled_csv_tables_report_real_table_candidates():
    payload = (
        "Customer Table\n"
        "Customer_ID,Customer_Name\n"
        "002001,Aarav Sharma\n"
        "002002,Diya Patel\n"
        "\n"
        "Product Table\n"
        "Product_ID,Product_Name,Price\n"
        "P001,Notebook,80\n"
        "P002,Pen,20\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_20_two_tables_ambiguous.csv")

    assert result["extraction_status"] == "ambiguous"
    assert result["records"] == []
    assert "separate plausible table section" in result["diagnostics"]["warnings"][0]
    assert [
        (candidate["cell_range"], candidate["columns"])
        for candidate in result["diagnostics"]["candidates"]
    ] == [
        ("A2:B9", ["Customer_ID", "Customer_Name"]),
        ("A7:C9", ["Product_ID", "Product_Name", "Price"]),
    ]


@pytest.mark.asyncio
async def test_extracts_excel_resaved_late_metadata_csv_with_trailing_commas():
    payload = (
        "\ufeffMK Monthly Customer Report,,,\r\n"
        "Confidential,,,\r\n"
        ",,,\r\n"
        "Report period,Dec-26,,\r\n"
        "Prepared by,MK Operations,,\r\n"
        ",,,\r\n"
        "Total rows expected,3,,\r\n"
        "Currency,INR,,\r\n"
        ",,,\r\n"
        "Customer_ID,Customer_Name,Phone,City\r\n"
        "401,Nila Bose,,\r\n"
        "402,Dev Malhotra,,\r\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_04_metadata_header_row10.csv")

    assert result["extraction_status"] == "warnings"
    assert [col["name"] for col in result["columns"]] == [
        "Customer_ID",
        "Customer_Name",
        "Phone",
        "City",
    ]
    assert result["diagnostics"]["detected_header_rows"] == [10]
    assert result["total_records"] == 2
    assert result["records"] == [
        {"Customer_ID": "401", "Customer_Name": "Nila Bose", "Phone": "", "City": ""},
        {"Customer_ID": "402", "Customer_Name": "Dev Malhotra", "Phone": "", "City": ""},
    ]


@pytest.mark.asyncio
async def test_ignores_partial_repeated_header_missing_trailing_column():
    payload = (
        "\ufeffCustomer_ID,Customer_Name,City,Phone\r\n"
        "701,Aarav Sharma,Hyderabad,\r\n"
        "702,Diya Patel,Pune,\r\n"
        "Customer_ID,Customer_Name,City,\r\n"
        "703,Kabir Reddy,Chennai,\r\n"
        "704,Anaya Singh,Delhi,\r\n"
    ).encode("utf-8")

    result = await extract_file_data(payload, ".csv", filename="MK_07_repeated_header_mid_data.csv")

    assert result["extraction_status"] == "warnings"
    assert result["total_records"] == 4
    assert [record["Customer_ID"] for record in result["records"]] == [
        "701",
        "702",
        "703",
        "704",
    ]
    assert result["diagnostics"]["ignored_rows"] == [
        {"row_number": 4, "reason": "repeated_header"}
    ]
