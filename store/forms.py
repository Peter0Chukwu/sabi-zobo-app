import uuid

from django import forms

from .models import Product, Vendor


class BankDetailsForm(forms.Form):
    bank_code = forms.ChoiceField(label="Bank", choices=[])
    account_number = forms.RegexField(
        regex=r"^[0-9]{10}$",
        max_length=10,
        error_messages={"invalid": "Enter a valid 10-digit account number."},
    )

    def __init__(self, *args, banks=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bank_code"].choices = [("", "Select your bank")] + [
            (b["code"], b["name"]) for b in (banks or [])
        ]


class CheckoutForm(forms.Form):
    product_id = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    latitude = forms.DecimalField(min_value=-90, max_value=90, decimal_places=6, max_digits=9)
    longitude = forms.DecimalField(min_value=-180, max_value=180, decimal_places=6, max_digits=9)


class VendorApplicationForm(forms.ModelForm):
    class Meta:
        model = Vendor
        fields = ["business_name", "address", "city", "phone", "latitude", "longitude"]
        help_texts = {
            "latitude": "Your pickup location latitude, e.g. 7.377500 for Ibadan.",
            "longitude": "Your pickup location longitude, e.g. 3.947000 for Ibadan.",
        }


class PickupForm(forms.Form):
    order_id = forms.IntegerField(min_value=1)
    code = forms.RegexField(regex=r"^[a-fA-F0-9]{8}$", max_length=8, label="Buyer pickup code")


class VendorStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=[("approved", "Approve / reactivate"), ("suspended", "Suspend")]
    )
    expected_status = forms.ChoiceField(choices=Vendor.STATUS_CHOICES, widget=forms.HiddenInput)
    reason = forms.CharField(
        max_length=150,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Record your review or suspension reason. Do not include sensitive documents.",
    )


class InventoryAdjustmentForm(forms.Form):
    change = forms.IntegerField(
        min_value=-1000000,
        max_value=1000000,
        label="Unit change",
        help_text="Positive units for stock received; negative units for damage or corrections. Never include reserved orders.",
    )
    expected_quantity = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    reason = forms.CharField(max_length=150, widget=forms.Textarea(attrs={"rows": 3}))

    def clean_change(self):
        change = self.cleaned_data["change"]
        if change == 0:
            raise forms.ValidationError("Enter a nonzero adjustment.")
        return change


class StockAllocationForm(forms.Form):
    submission_id = forms.UUIDField(initial=uuid.uuid4, widget=forms.HiddenInput)
    vendor = forms.ModelChoiceField(
        queryset=Vendor.objects.filter(status="approved").order_by("business_name")
    )
    product = forms.ModelChoiceField(
        queryset=Product.objects.filter(is_active=True).order_by("name")
    )
    quantity = forms.IntegerField(min_value=1, max_value=1000000)
    reason = forms.CharField(
        max_length=150,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Only allocate stock physically received at this location.",
    )
