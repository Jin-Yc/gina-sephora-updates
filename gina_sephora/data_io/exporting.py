"""Create a portable Excel download from the complete allocation details."""
from io import BytesIO
from itertools import repeat
import re

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _summarize_cdc_shipments(details: pd.DataFrame) -> pd.DataFrame:
    shipment_columns = [column for column in details if re.fullmatch(r"CDC\d+ 出库", column)]
    if not shipment_columns:
        return details

    first_column = list(details.columns).index(shipment_columns[0])
    shipment_columns.sort(key=lambda column: int(column.removesuffix(" 出库")[3:]))
    warehouses = [column.removesuffix(" 出库") for column in shipment_columns]
    preferred_cdcs = details["优先 CDC"] if "优先 CDC" in details else repeat(None)
    summaries = []
    for preferred, quantities in zip(preferred_cdcs, details[shipment_columns].itertuples(index=False, name=None)):
        # An incomplete row cannot establish which warehouse shipped the most.
        if any(pd.isna(quantity) for quantity in quantities):
            summaries.append(None)
            continue
        preferred_warehouse = str(preferred)
        warehouse, quantity = max(zip(warehouses, quantities),
                                  key=lambda shipment: (shipment[1], shipment[0] == preferred_warehouse))
        summaries.append(warehouse if quantity > 0 else None)

    export_details = details.drop(columns=shipment_columns)
    export_details.insert(first_column, "CDC出库明细", summaries)
    return export_details


def details_to_excel(details: pd.DataFrame) -> bytes:
    if len(details) > 1_048_575 or len(details.columns) > 16_384:
        raise ValueError("明细数量超出单个 Excel 工作表的容量，请减少本次分货范围。")
    details = _summarize_cdc_shipments(details)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "门店分货与CDC明细"
    columns = list(details.columns)
    sheet.append(columns)
    body_font = Font(name="Calibri", size=11)
    integer_columns = {"allocation", "实际出库量", "缺货量", "调货数量", "基础 allocation",
                       "SKU DM", "门店 DM", "DM 加量", "最终分配量", "DM 需求", "DM 实际出库", "常规实际出库"}
    integer_columns.update(column for column in columns if column.endswith(" 出库"))
    integer_columns.update({"Mini", "Total Stock", "Order Quantity", "原始需求量", "需求量", "比例缩减量", "比例增加量", "未满足需求量"})

    for row_number, values in enumerate(details.itertuples(index=False, name=None), start=2):
        for column_number, value in enumerate(values, start=1):
            if pd.isna(value):
                value = None
            elif hasattr(value, "item"):
                value = value.item()
            cell = sheet.cell(row_number, column_number, value)
            cell.font = body_font
            if isinstance(value, str):
                # Keep identifiers/leading zeroes and literal text, including strings
                # beginning with '='. User data must not become an Excel formula.
                cell.data_type = "s"
            column = columns[column_number - 1]
            if column in {"CDC 库存合计", "Mini 需求", "Mini 实际出库"}:
                cell.number_format = "#,##0"
            elif column in {"SOB", "自动比例", "实际使用比例"}:
                cell.number_format = "0.00%"
            elif column in integer_columns:
                cell.number_format = "0"
            elif column in {"Sales qty", "有效门店总销量", "理论分货量"}:
                cell.number_format = "0.####"

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="24476B")
    for cell in sheet[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 32
    for index, column in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = (
            40 if column == "storename" else 28 if column == "状态"
            else 22 if column in {"有效门店总销量", "销量来源货号"} else 18
        )
    # Freeze the identifier columns through Store, as well as the header.
    frozen_columns = columns.index("Store") + 1 if "Store" in columns else 0
    sheet.freeze_panes = f"{get_column_letter(frozen_columns + 1)}2"
    sheet.auto_filter.ref = sheet.dimensions
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
