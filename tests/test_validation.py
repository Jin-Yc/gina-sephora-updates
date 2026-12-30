"""Shared SKU inventory validation for the two allocation modes."""
from io import BytesIO
import unittest

from openpyxl import load_workbook

from gina_sephora.data_io.validation import validate_uploads
from gina_sephora.services.workflows import EXISTING_STOCK, NEW_STOCK, calculate_for_mode
from tests.fixtures import existing_inputs


class DynamicDMTests(unittest.TestCase):
    def validate(self, total=310, flagged=246, rules=(310, 246, 315, 251, 0, None), enabled=True):
        master, sales = existing_inputs(
            items=[[str(i), "item", 400, 400, 0, 0] for i in range(len(rules))],
            stores=[(str(i), "CDC2") for i in range(total)],
        )
        book = load_workbook(BytesIO(master))
        book["SKU"]["G1"] = book["Store list"]["E1"] = "DM"
        for i, rule in enumerate(rules, 2):
            book["SKU"].cell(i, 7, rule)
        for i in range(flagged):
            book["Store list"].cell(i + 2, 5, 1)
        stream = BytesIO()
        book.save(stream)
        book.close()
        return validate_uploads(stream.getvalue(), sales, use_dm=enabled)

    def test_dynamic_and_legacy_rules(self):
        result = self.validate()
        self.assertFalse(result.errors, result.errors)
        allocation = calculate_for_mode(NEW_STOCK, result, use_dm=True)
        expected = [310, 246, 310, 246, 0, 0]
        self.assertEqual(expected, allocation.summary["SKU DM"].tolist())
        self.assertEqual(expected, allocation.summary["DM 实际出库合计"].tolist())
        rows = allocation.details.query("Material == '1'")
        self.assertTrue(rows["DM 实际出库"].eq(rows["门店 DM"]).all())

    def test_invalid_counts_and_disabled_dm(self):
        result = self.validate(total=5, flagged=2, rules=(3, 5.5, -1, "bad"))
        self.assertIn("2、3、4、5", result.errors[0])
        self.assertFalse(self.validate(total=5, flagged=2, rules=(3,), enabled=False).errors)

    def test_zero_or_all_flagged(self):
        for flagged in (0, 4):
            result = self.validate(total=4, flagged=flagged, rules=(0, 4, 251))
            allocation = calculate_for_mode(NEW_STOCK, result, use_dm=True)
            self.assertEqual([0, 4, flagged], allocation.summary["SKU DM"].tolist())

    def test_actual_counts_override_legacy_only_when_used(self):
        for total, flagged in [(251, 246), (320, 315)]:
            result = self.validate(total, flagged, rules=(total, flagged))
            self.assertEqual(1, sum("冲突" in warning for warning in result.warnings))
            allocation = calculate_for_mode(NEW_STOCK, result, use_dm=True)
            self.assertEqual([total, flagged], allocation.summary["DM 实际出库合计"].tolist())
        unused = self.validate(251, 246, rules=(246,))
        self.assertFalse(any("冲突" in warning for warning in unused.warnings))


class BlankWarehouseTests(unittest.TestCase):
    def test_blank_warehouse_stock_is_zero_in_both_allocation_modes(self):
        inputs = existing_inputs(
            items=[["A", "A", 8, None, 8, "  "], ["B", "B", 0, None, None, None]],
            records=[["A", "002", 4, 8, 0, 0], ["B", "002", 2, 1, 0, 0]],
        )
        for mode in (NEW_STOCK, EXISTING_STOCK):
            with self.subTest(mode=mode.id):
                result = validate_uploads(*inputs, existing_stock=mode == EXISTING_STOCK)
                self.assertFalse(result.errors, result.errors)
                self.assertEqual([[0, 8, 0], [0, 0, 0]], result.tables["SKU"][result.warehouses].values.tolist())
                allocation = calculate_for_mode(mode, result)
                self.assertEqual([8, 0], allocation.summary["实际出库合计"].tolist())
                self.assertEqual(0, allocation.details["CDC2 出库"].sum())

    def test_invalid_inventory_and_total_are_still_rejected(self):
        for total, stock, expected_error in (
            (8, "-", "有效数字"), (8, "#DIV/0!", "有效数字"),
            (8, -1, "非负整数"), (8, 0.5, "非负整数"),
            (None, None, "Total QTY 必须填写"), (9, None, "Total QTY 不等于各仓库库存之和"),
        ):
            with self.subTest(total=total, stock=stock):
                result = validate_uploads(*existing_inputs(items=[["A", "A", total, stock, 8, 0]]))
                self.assertTrue(any(expected_error in message for message in result.errors), result.errors)
