from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView

from . import tcgdex
from .collection import add_to_collection
from .forms import AddCardForm


class SignUpView(CreateView):
    """Create an account and log the new user straight in."""

    form_class = UserCreationForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("my_collection")

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        return response


@login_required
def my_collection(request):
    # Start from the user, so other people's rows can't be included.
    items = request.user.collection_items.select_related("card")
    return render(request, "cards/my_collection.html", {"items": items})


@login_required
def add_card_search(request):
    return render(request, "cards/add_card.html")


@login_required
def card_search_results(request):
    """The fragment HTMX swaps into the Add Card page."""
    query = {
        "name": request.GET.get("name", "").strip(),
        "set_name": request.GET.get("set", "").strip(),
        "number": request.GET.get("number", "").strip(),
    }
    context = {"searched": any(query.values()), "max_results": tcgdex.MAX_RESULTS}
    try:
        context["results"] = tcgdex.search_cards(**query)
    except tcgdex.TCGdexError:
        # Still a 200: HTMX doesn't display error responses.
        context["failed"] = True
    return render(request, "cards/_search_results.html", context)


@login_required
def add_card(request, tcgdex_id):
    # Fetch from TCGdex first; the database is only written after this succeeds.
    try:
        card_data = tcgdex.get_card(tcgdex_id)
    except tcgdex.CardNotFound:
        raise Http404("TCGdex has no card with that ID.")
    except tcgdex.TCGdexError:
        return render(request, "cards/tcgdex_unavailable.html", status=503)

    variants = tcgdex.available_variants(card_data)
    form = AddCardForm(request.POST or None, variants=variants)
    if form.is_valid():
        add_to_collection(request.user, card_data, **form.cleaned_data)
        return redirect("my_collection")

    return render(
        request,
        "cards/add_card_confirm.html",
        {"card": card_data, "form": form, "variants": variants},
    )
