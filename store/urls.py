from django.urls import path

from . import operations, views

urlpatterns = [
    path("operations/payouts/", operations.payout_list, name="operations_payouts"),
    path("operations/payouts/<int:pk>/", operations.payout_review, name="operations_payout_review"),
    path("operations/orders/", operations.order_list, name="operations_orders"),
    path("operations/orders/<int:pk>/", operations.order_review, name="operations_order_review"),
    path("operations/customers/", operations.customer_list, name="operations_customers"),
    path(
        "operations/customers/<int:pk>/",
        operations.customer_review,
        name="operations_customer_review",
    ),
    path("operations/vendors/", operations.vendor_list, name="operations_vendors"),
    path("operations/vendors/<int:pk>/", operations.vendor_detail, name="operations_vendor_detail"),
    path("operations/inventory/", operations.inventory_list, name="operations_inventory"),
    path(
        "operations/inventory/allocate/",
        operations.inventory_allocate,
        name="operations_inventory_allocate",
    ),
    path(
        "operations/inventory/<int:pk>/adjust/",
        operations.inventory_adjust,
        name="operations_inventory_adjust",
    ),
    path("operations/products/", operations.products, name="operations_products"),
    path("operations/products/add/", operations.product_edit, name="operations_product_add"),
    path(
        "operations/products/<int:pk>/edit/",
        operations.product_edit,
        name="operations_product_edit",
    ),
    path("operations/records/<str:section>/", operations.records, name="operations_records"),
    path("how-it-works/", views.how_it_works, name="how_it_works"),
    path("", views.product_page, name="product_page"),
    path("checkout/", views.checkout_view, name="checkout"),
    path("orders/<int:pk>/", views.order_detail, name="order_detail"),
    path("orders/<int:pk>/pay/", views.start_payment, name="start_payment"),
    path("orders/<int:pk>/pickup-code/", views.pickup_code, name="pickup_code"),
    path("orders/<int:pk>/cancel/", views.cancel_order, name="cancel_order"),
    path("payment/callback/", views.payment_callback, name="payment_callback"),
    path("payment/webhook/", views.payment_webhook, name="payment_webhook"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("bank-details/", views.bank_details, name="bank_details"),
    path("partners/apply/", views.vendor_apply, name="vendor_apply"),
    path("partners/dashboard/", views.vendor_dashboard, name="vendor_dashboard"),
    path("operations/", views.analytics, name="analytics"),
    path("health/", views.health, name="health"),
]
