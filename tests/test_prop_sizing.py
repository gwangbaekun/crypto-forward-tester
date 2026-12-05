import unittest

from common.prop_sizing import order_plan, target_notional_usd


class TargetNotionalTests(unittest.TestCase):
    def test_initial_balance(self):
        self.assertAlmostEqual(target_notional_usd(10000, 7, 10.66), 6566.6041, places=4)

    def test_follows_current_balance(self):
        self.assertAlmostEqual(target_notional_usd(9800, 7, 10.66), 6435.2720, places=4)

    def test_zero_balance_is_an_error(self):
        with self.assertRaises(ValueError):
            target_notional_usd(0, 7, 10.66)

    def test_zero_mdd_is_an_error(self):
        with self.assertRaises(ValueError):
            target_notional_usd(10000, 0, 10.66)


class OrderPlanTests(unittest.TestCase):
    def test_ftmo_us100_values(self):
        plan = order_plan(100000, 7, 12.2, 26900.0, 1.0, 100, 1, 1, 100000)
        self.assertAlmostEqual(plan["notional_usd"], 57377.049, places=2)
        self.assertEqual(plan["volume"], 214)
        self.assertAlmostEqual(plan["units"], 2.14)
        self.assertAlmostEqual(plan["order_usd"], 57566.0)

    def test_rounds_up_to_step(self):
        self.assertEqual(order_plan(10000, 7, 10.66, 2452.25, 1.0, 100, 10, 10, 5000)["volume"], 270)

    def test_exact_step_is_kept(self):
        self.assertEqual(order_plan(10000, 6.5, 10, 2500.0, 1.0, 100, 10, 10, 5000)["volume"], 260)

    def test_size_below_minimum_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "minVolume"):
            order_plan(10000, 7, 12.2, 26900.0, 1.0, 100, 100, 100, 7500)

    def test_size_above_maximum_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "maxVolume"):
            order_plan(100000000, 7, 12.2, 26900.0, 1.0, 100, 1, 1, 100000)

    def test_price_in_another_currency_is_converted(self):
        usd = order_plan(100000, 7, 12.2, 26900.0, 1.0, 100, 1, 1, 100000)
        eur = order_plan(100000, 7, 12.2, 24000.0, 1.16, 100, 1, 1, 100000)
        jpy = order_plan(100000, 7, 12.2, 50000.0, 0.0065, 100, 1, 1, 100000)
        self.assertEqual((usd["volume"], eur["volume"], jpy["volume"]), (214, 207, 17655))
        self.assertAlmostEqual(eur["order_usd"], 2.07 * 24000.0 * 1.16)

    def test_zero_price_is_an_error(self):
        with self.assertRaises(ValueError):
            order_plan(10000, 7, 10.66, 0, 1.0, 100, 10, 10, 5000)


if __name__ == "__main__":
    unittest.main()
