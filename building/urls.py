from django.urls import path
from ledger import views, access

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", access.login, name="login"),
    path("logout/", access.logout, name="logout"),
    path("start/", views.start, name="start"),
    path("units/add/", views.unit_form, name="unit_add"),
    path("units/<int:pk>/opening/", views.unit_form, name="unit_edit"),
    path("units/<int:pk>/statement/", views.summary, name="summary"),
    path("residents/", views.residents, name="residents"),
    path("residents/<int:unit_id>/add/", views.residence_edit, name="residence_add"),
    path("residents/<int:unit_id>/<int:pk>/", views.residence_edit, name="residence_edit"),
    path("bills/add/", views.bill_form, name="bill_add"),
    path("bills/<int:pk>/edit/", views.bill_form, name="bill_edit"),
    path("charge/", views.charge_form, name="charge"),
    path("deposits/add/", views.deposit_form, name="deposit_add"),
    path("deposits/<int:pk>/", views.deposit_form, name="deposit_edit"),
]
