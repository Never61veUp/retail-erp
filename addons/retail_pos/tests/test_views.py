from odoo.tests import tagged

from .common import RetailPosCommon


@tagged("post_install", "-at_install")
class TestRetailPosViews(RetailPosCommon):
    def test_wizard_form_view_loads(self):
        views = self.env["retail.pos.provision.wizard"].get_views([(False, "form")])

        self.assertTrue(views)
        self.assertTrue(self.env.ref("retail_pos.menu_retail_pos_provision"))
