from django import forms

from .models import Vendor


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
