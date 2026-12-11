"""Shared SKU inventory validation for the two allocation modes."""
import unittest

from gina_sephora.data_io.validation import validate_uploads
from gina_sephora.services.workflows import EXISTING_STOCK, NEW_STOCK, calculate_for_mode
from tests.fixtures import existing_inputs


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
