from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.decorators.vary import vary_on_headers
from django.views.generic import CreateView

from . import queries, tcgdex
from .collection import add_to_collection, update_item
from .demo import TooManyDemos, create_demo_account
from .forms import AddCardForm, CollectionFilterForm, EditItemForm
from .security import client_ip


def healthz(request):
    """Railway calls this to see that a new deploy is up before using it."""
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    """The landing page, or straight to the collection when logged in."""
    if request.user.is_authenticated:
        return redirect("my_collection")
    return render(request, "cards/home.html")


@require_POST  # a link, crawler or link preview only ever sends GET
def start_demo(request):
    if request.user.is_authenticated:
        return redirect("my_collection")
    try:
        user = create_demo_account(client_ip(request))
    except TooManyDemos:
        messages.error(
            request,
            "You've started several demos in the last hour. "
            "Try again later, or sign up.",
        )
        return redirect("home")
    if user is None:
        messages.error(request, "The demo isn't ready yet. Please try again later.")
        return redirect("home")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("my_collection")


class SignUpView(CreateView):
    """Create an account and log the new user straight in."""

    form_class = UserCreationForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("my_collection")

    def form_valid(self, form):
        response = super().form_valid(form)
        # With two backends configured, login() has to be told which one.
        login(
            self.request,
            self.object,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        return response


@login_required
# One URL returns a full page or a fragment, so caches must tell them apart.
@vary_on_headers("HX-Request")
def my_collection(request):
    form = CollectionFilterForm(request.GET, types=queries.owned_types(request.user))
    filters = form.filters()
    items = queries.collection_items(request.user, **filters)
    is_filtered = any(name != "sort" for name in filters)
    context = {
        "form": form,
        "items": items,
        "is_filtered": is_filtered,
        "shown_value": queries.value_of(items) if is_filtered else None,
    }
    if request.headers.get("HX-Request"):
        # The fragment also replaces the "cards shown" value above the form.
        context["swap_shown_value"] = True
        return render(request, "cards/_collection_results.html", context)
    context["value"] = queries.collection_value(request.user)
    context["has_cards"] = queries.user_items(request.user).exists()
    return render(request, "cards/my_collection.html", context)


def _return_url(request):
    """Back to the filtered view the user came from, if it is on this site."""
    url = request.POST.get("next") or request.GET.get("next")
    if url and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return url
    return reverse("my_collection")


@login_required
def edit_item(request, pk):
    # Another user's row is simply not found.
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    form = EditItemForm(
        request.POST or None,
        initial={
            "quantity": item.quantity,
            "condition": item.condition,
            "notes": item.notes,
        },
    )
    if form.is_valid():
        kept = update_item(item, **form.cleaned_data)
        if kept.pk != pk:
            messages.success(
                request,
                f"Merged with your other {kept.get_condition_display()} copies of "
                f"{kept.card.name}. You now have {kept.quantity}.",
            )
        return redirect(_return_url(request))
    return render(
        request,
        "cards/edit_item.html",
        {"item": item, "form": form, "next": _return_url(request)},
    )


@login_required
@require_POST
def remove_item(request, pk):
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    name = item.card.name
    item.delete()
    messages.success(request, f"Removed {name} from your collection.")
    return redirect(_return_url(request))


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
