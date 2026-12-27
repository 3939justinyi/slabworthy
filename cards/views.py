import uuid
from dataclasses import asdict
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.views.decorators.vary import vary_on_headers
from django.views.generic import CreateView

from . import (
    claude,
    graded,
    grading,
    guide,
    identify,
    look,
    photo_check,
    photo_rules,
    pricetracker,
    queries,
    readings,
    real_grade,
    result,
    tcgdex,
    worth,
)
from .collection import (
    add_to_collection,
    remove_real_grade,
    save_answers,
    save_centering,
    save_label,
    save_real_grade,
    update_item,
)
from .demo import (
    PHOTO_CARD,
    SAMPLE_GRADE_CARDS,
    TooManyDemos,
    create_demo_account,
    has_sample_photos,
    is_demo,
    sample_photo,
)
from .forms import (
    AddCardForm,
    CollectionFilterForm,
    EditItemForm,
    LabelForm,
    OrderForm,
    PhotoForm,
    RealGradeForm,
    SelfCheckForm,
    slab_choices,
    too_large_message,
)
from .models import FLAW_ANSWERS, CenteringCheck, FlawArea, GradingCompany
from .security import client_ip

POCKETS_A_PAGE = 9  # in the binder
NEWEST_GRADES = 4  # shown under the form on It came back
KEPT_PHOTOS = (
    "This check has a real grade, so its photos are kept. Remove the grade to "
    "change them."
)

# What the self check asks about each area.
FLAW_QUESTIONS = {
    FlawArea.CORNERS: "Are all four sharp, front and back?",
    FlawArea.EDGES: "Any white showing along the back?",
    FlawArea.SURFACE: "Tilt it under the light. Any marks?",
}


def healthz(request):
    """Railway calls this to see that a new deploy is up before using it."""
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    """The landing page, or straight to the collection when logged in."""
    if request.user.is_authenticated:
        return redirect("my_collection")
    return render(request, "cards/home.html")


def grading_guide(request):
    """What each company allows at each grade. Anyone can read it."""
    context = guide.build(queries.centering_standards(), queries.flaw_rules())
    return render(request, "cards/guide.html", context)


@require_POST  # it changes a cookie, which a link shouldn't do
def set_mode(request):
    """Switch to light or dark, then go back to the page the button was on."""
    mode = request.POST.get("mode")
    if mode not in look.MODES:
        return HttpResponseBadRequest("Choose light or dark.")
    # The address the browser shows, including filters HTMX put there since the
    # page loaded, which a hidden field in the form wouldn't have.
    back = request.META.get("HTTP_REFERER")
    if not (back and _is_on_this_site(request, back)):
        back = reverse("home")
    response = redirect(back)
    look.remember(response, look.MODE_COOKIE, mode)
    return response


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
    asked = form.cleaned_data.get("view")
    view = look.chosen_view(request, asked)
    context = {
        "form": form,
        "items": items,  # every match, which the list shows
        "view": view,
        "sort_name": form.sort_name(),
        "is_filtered": is_filtered,
        "shown_value": queries.value_of(items) if is_filtered else None,
    }
    if view == "binder":
        # A page number that's out of range or isn't one still shows a page.
        page = Paginator(items, POCKETS_A_PAGE).get_page(request.GET.get("page"))
        context["page"] = page
        # Empty pockets keep the pager still on a last page that isn't full.
        if page.paginator.num_pages > 1:
            context["empty_pockets"] = range(POCKETS_A_PAGE - len(page))
    # Marks the cards worth grading, only among those being shown.
    graded.add_grading_notes(page if view == "binder" else items)
    context |= queries.collection_summary(request.user)

    if request.headers.get("HX-Request"):
        # The fragment also replaces what's above the results and depends on them.
        context["swap_above"] = True
        response = render(request, "cards/_collection_results.html", context)
    else:
        if is_demo(request.user):
            # For the "Things to try" list.
            context["sample_items"] = queries.sample_checked_items(
                request.user, SAMPLE_GRADE_CARDS
            )
            context["photo_item"] = queries.card_item(request.user, PHOTO_CARD)
            context["can_read_photos"] = claude.is_set_up()
        context["value"] = queries.collection_value(request.user)
        context["graded_count"] = queries.real_grades(request.user).count()
        response = render(request, "cards/my_collection.html", context)
    if asked:
        look.remember(response, look.VIEW_COOKIE, asked)
    return response


def _return_url(request):
    """Back to the filtered view the user came from, if it is on this site."""
    url = request.POST.get("next") or request.GET.get("next")
    if url and _is_on_this_site(request, url):
        return url
    return reverse("my_collection")


def _is_on_this_site(request, url):
    """Whether a redirect there stays here, and on HTTPS if we are."""
    return url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )


def _item_url(pk, next_url):
    """A card's page, remembering which collection view to go back to."""
    return f"{reverse('item', args=[pk])}?{urlencode({'next': next_url})}"


@login_required
# Swiping back from the check page must show the check just saved.
@never_cache
def item_page(request, pk):
    """One card: its details, past centering checks, and editing."""
    # Another user's row is simply not found.
    item = get_object_or_404(queries.collection_items(request.user), pk=pk)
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
        else:
            messages.success(request, "Saved.")
        return redirect(_item_url(kept.pk, _return_url(request)))
    history = queries.centering_history(item)
    standards = queries.centering_standards()
    rules = queries.flaw_rules()
    for entry in history:
        sides = dict(entry["sides"])
        entry["result"] = _result(
            request, item, entry["check"], sides, standards, rules
        )
    # The newest check with both sides, which the note at the top is judged by.
    full = next((e for e in history if None not in dict(e["sides"]).values()), None)
    if full:
        full["answers_note"] = True
    graded.add_grading_notes([item])
    context = {
        "item": item,
        "form": form,
        "history": history,
        "thin_top": item.card.supertype in grading.THIN_TOP,
        "label_length": CenteringCheck.LABEL_LENGTH,
        "next": _return_url(request),
    }
    return render(request, "cards/item.html", context)


@login_required
@require_POST
def remove_item(request, pk):
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    name = item.card.name
    item.delete()
    messages.success(request, f"Removed {name} from your collection.")
    return redirect(_return_url(request))


@login_required
def centering_page(request, pk):
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    context = {
        "item": item,
        "rules": photo_rules.PHOTO_RULES,
        "sides": CenteringCheck.SIDES,
        "visit": uuid.uuid4(),
        # Open for someone who hasn't done this before.
        "open_rules": not queries.has_checked(request.user),
        "label_length": CenteringCheck.LABEL_LENGTH,
        "next": _return_url(request),
        "use_sample": has_sample_photos(request.user, item),
    }
    return render(request, "cards/centering.html", context)


@login_required
@require_POST
def centering_side(request, pk, side):
    """Check one side's photo and return that side's part of the page again,
    and the result under both sides.

    A refusal is still a 200, because HTMX doesn't display error responses.
    """
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    if side not in CenteringCheck.SIDES:
        raise Http404("A card has a front and a back.")
    visit = _visit(request)
    if visit is None:
        return HttpResponseBadRequest("Reload the page and try again.")

    use_sample = has_sample_photos(request.user, item)
    before = queries.centering_check(item, visit)
    kept = bool(before and queries.saved_grade(before))
    # A graded check's photo isn't even read.
    photo, refusal = (None, KEPT_PHOTOS) if kept else _photo(request, side, use_sample)
    if photo is None:
        result = photo_check.Result(refusal=refusal)
    else:
        result = photo_check.check(photo, side)
        if result.found:
            save_centering(item, visit, side, result.found)

    # What's saved for each side, which a refused retake leaves alone.
    check = queries.centering_check(item, visit)
    sides = {
        name: queries.saved_centering(check, name) for name in CenteringCheck.SIDES
    }
    context = {
        "item": item,
        "side": side,
        "visit": visit,
        "result": result,
        "saved": sides[side],
        # The result takes both sides, so each upload replaces it too.
        "shown": _result(
            request,
            item,
            check,
            sides,
            queries.centering_standards(),
            queries.flaw_rules(),
        ),
        "thin_top": item.card.supertype in grading.THIN_TOP,
        "swap_result": True,
        "use_sample": use_sample,
        "kept": kept,
    }
    response = render(request, "cards/_centering_side.html", context)
    if result.found:
        # The label field listens for this and saves itself again, in case it
        # was typed before there was a check to put it on.
        response["HX-Trigger"] = "check-saved"
    return response


def _photo(request, side, sample_allowed):
    """(the photo's bytes, "") or (None, why it was refused).

    A demo can send "sample" instead of a file, to use our photo of that side.
    From here on it's treated as an upload is.
    """
    if "sample" in request.POST:
        if not sample_allowed:
            raise Http404("There's no sample photo here.")
        return sample_photo(side), ""
    return _uploaded_photo(request)


def _uploaded_photo(request):
    """(the uploaded photo's bytes, "") or (None, why it was refused)."""
    form = PhotoForm(request.POST, request.FILES)
    # An upload too big to hold in memory is dropped, so it looks like no file.
    size = int(request.META.get("CONTENT_LENGTH") or 0)
    if not request.FILES and size > settings.FILE_UPLOAD_MAX_MEMORY_SIZE:
        return None, too_large_message()
    if not form.is_valid():
        return None, form.errors["photo"][0]
    return form.cleaned_data["photo"], ""


def _result(request, item, check, sides, standards, rules):
    """What _result.html shows for one check, or None if nothing was measured.

    sides is {"front": Centering or None, "back": the same}, as saved on check.
    Grades, the self check and the grading answer take both.
    """
    missing = [side for side, found in sides.items() if found is None]
    if len(missing) == len(sides):
        return None
    shown = {"rulers": result.rulers(sides, item.card.supertype, standards)}
    if missing:
        return shown | {"missing": missing[0]}
    centered, ceilings = _ceilings(item, check, sides, standards, rules)
    if real := queries.saved_grade(check):
        # Nothing is judged again: the answers are shown as they were left.
        return shown | result.allowed(centered) | {
            "real": real,
            "saw": _saw(check),
            "short": real.graded_words,
        }
    judged = graded.shown_unasked(
        item, ceilings, standards, any_age=is_demo(request.user)
    )
    # The heading and rulers are about centering. The rest counts the self check.
    return shown | result.allowed(centered) | {
        "short": result.short(ceilings[0]),  # PSA's, for an older check's line
        "questions": _questions(check),
        "grading": _grading(request, check, ceilings, judged),
    }


def _ceilings(item, check, sides, standards, rules):
    """(what the centering allows, what it and the self check allow)."""
    centered = grading.centering_ceilings(
        sides["front"], sides["back"], item.card.supertype, standards
    )
    return centered, grading.highest_ceilings(
        centered, check.answers, rules, standards
    )


def _questions(check):
    """The self check's questions, with what's been picked on this check."""
    return [
        {
            "area": area.value,
            "title": area.label,
            "question": FLAW_QUESTIONS[area],
            "choices": [
                (value, label, getattr(check, area) == value)
                for value, label in FLAW_ANSWERS[area]
            ],
        }
        for area in FlawArea
    ]


def _saw(check):
    """[(area, what was picked)] for a check that no longer asks."""
    return [
        (area.label, dict(FLAW_ANSWERS[area]).get(getattr(check, area), "Not answered"))
        for area in FlawArea
    ]


def _grading(request, check, ceilings, judged, *, form=None, problem=""):
    """What _grading.html shows: the answer panel and the two folds under it.

    ceilings is from grading.highest_ceilings. judged is what graded.estimate
    returns, or None while there are no verdicts to show. form holds other
    numbers for the order, once they've been sent.
    """
    by_company = {ceiling.company: ceiling for ceiling in ceilings}
    context = {
        "highest": result.highest(ceilings, check.answers),
        "form": form or OrderForm(initial=asdict(worth.Order())),
        "problem": problem,
        "companies": [{"ceiling": ceiling} for ceiling in ceilings],
    }
    can_look_up = pricetracker.is_set_up() and not is_demo(request.user)
    if judged:
        date = judged["graded_date"]
        raw = judged["raw"]
        context |= {
            "headline": result.headline(judged["verdicts"]),
            "reason": result.reason(
                judged["verdicts"], raw.price_usd if raw else None
            ),
            "graded_date": date,
            "raw": judged["raw"],
            "companies": [
                {"ceiling": by_company[verdict.company], "verdict": verdict}
                for verdict in judged["verdicts"]
            ],
        }
        if date and can_look_up and graded.are_old(date):
            context["button"] = "Get new prices"
    elif not (form and form.errors):
        # The demo's button needs no key: it can only say why there's nothing.
        if pricetracker.is_set_up() or is_demo(request.user):
            context["button"] = "Show graded prices"
        else:
            context["not_set_up"] = True
    return context


def _visit(request):
    """Which opening of the check page this is, or None if it isn't one."""
    try:
        return uuid.UUID(request.POST.get("visit", ""))
    except ValueError:
        return None


def _checked_both_sides(request, pk):
    """(item, visit, check, sides) for a request about one finished check.

    A 404 for another user's card, or a check without both sides. None if the
    request doesn't say which check.
    """
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    visit = _visit(request)
    if visit is None:
        return None
    check = queries.centering_check(item, visit)
    sides = {
        name: queries.saved_centering(check, name) for name in CenteringCheck.SIDES
    }
    if None in sides.values():
        raise Http404("That check doesn't have both sides.")
    return item, visit, check, sides


def _kept(request, item, visit, real):
    """The answer to a tap on a check that has had a real grade saved since the
    page was opened: nothing changes, and the grade takes the panel's place.
    """
    context = {"item": item, "visit": visit, "real": real, "kept": True}
    return render(request, "cards/_real_grade.html", context)


def _grading_response(request, item, visit, check, ceilings, judged, **extra):
    """The answer panel and its folds, to swap in where they were."""
    context = {
        "item": item,
        "visit": visit,
        "thin_top": item.card.supertype in grading.THIN_TOP,
        "grading": _grading(request, check, ceilings, judged, **extra),
    }
    # A card's page has a note at the top that this may have changed. The check
    # page has none.
    page = urlsplit(request.headers.get("HX-Current-URL", "")).path
    if page == reverse("item", args=[item.pk]):
        noted = queries.collection_items(request.user).get(pk=item.pk)
        graded.add_grading_notes([noted])
        context["card_note"] = noted
        # An older check is folded to a line there, which gives its PSA grade.
        if queries.newest_check(item).pk != check.pk:
            context["line_grade"] = result.short(ceilings[0])
    return render(request, "cards/_grading.html", context)


@login_required
@require_POST  # a lookup costs credits, so a link alone mustn't start one
def graded_prices(request, pk):
    """The answer panel and the folds under it, for one check's card.

    "Show graded prices" and "Get new prices" send no numbers, and only they can
    spend credits, when no saved prices are fresh. Recalculate sends the numbers
    for the order, and uses the saved prices. Problems are still a 200, because
    HTMX doesn't display error responses.
    """
    found = _checked_both_sides(request, pk)
    if found is None:
        return HttpResponseBadRequest("Reload the page and try again.")
    item, visit, check, sides = found
    if real := queries.saved_grade(check):
        return _kept(request, item, visit, real)  # and nothing is looked up
    standards = queries.centering_standards()
    _, ceilings = _ceilings(item, check, sides, standards, queries.flaw_rules())

    judged, form, problem = None, None, ""
    if "cards" in request.POST:
        form = OrderForm(request.POST)
        if form.is_valid():
            order = worth.Order(**form.cleaned_data)
            judged = graded.recalculate(item, ceilings, standards, order)
        else:
            problem = "Check the numbers below."
    else:
        try:
            judged = graded.estimate(
                item,
                ceilings,
                standards,
                worth.Order(),
                may_look_up=not is_demo(request.user),
            )
        except pricetracker.NotSetUp:
            problem = "Graded prices aren't set up."
        except graded.NoDemoLookups:
            problem = "The demo doesn't look up graded prices. Sign up to see them."
        except pricetracker.OutOfCredits:
            problem = "Today's graded price lookups are used up. Try again tomorrow."
        except (pricetracker.PriceTrackerError, tcgdex.TCGdexError):
            problem = "Couldn't get graded prices just now. Try again in a minute."
        if problem:
            # What was on the page stays there.
            judged = graded.shown_unasked(
                item, ceilings, standards, any_age=is_demo(request.user)
            )
    return _grading_response(
        request, item, visit, check, ceilings, judged, form=form, problem=problem
    )


@login_required
@require_POST
def self_check(request, pk):
    """Save what was just picked, and return the answer panel to match.

    It never looks anything up: a lookup already saved every grade we list, so
    the saved prices cover whatever grade an answer leads to.
    """
    found = _checked_both_sides(request, pk)
    if found is None:
        return HttpResponseBadRequest("Reload the page and try again.")
    item, visit, check, sides = found
    if real := queries.saved_grade(check):
        return _kept(request, item, visit, real)
    answers = SelfCheckForm(request.POST)
    if not answers.is_valid():
        return HttpResponseBadRequest("Pick one of the answers shown.")
    save_answers(check, answers.cleaned_data)
    standards = queries.centering_standards()
    _, ceilings = _ceilings(item, check, sides, standards, queries.flaw_rules())

    # The page sends the order's numbers along, so a tap doesn't undo them.
    order, form = worth.Order(), None
    sent = OrderForm(request.POST)
    if "cards" in request.POST and sent.is_valid():
        other = worth.Order(**sent.cleaned_data)
        if other != order:
            order, form = other, sent
    judged = graded.shown_unasked(
        item, ceilings, standards, any_age=is_demo(request.user)
    )
    if judged and form:
        judged = graded.recalculate(item, ceilings, standards, order)
    return _grading_response(
        request, item, visit, check, ceilings, judged, form=form
    )


@login_required
@require_POST
def centering_label(request, pk):
    """Save a check's label and return a few words to show beside the field."""
    item = get_object_or_404(queries.user_items(request.user), pk=pk)
    visit = _visit(request)
    if visit is None:
        return HttpResponseBadRequest("Reload the page and try again.")
    form = LabelForm(request.POST)
    if not form.is_valid():
        return _status(f"Use {CenteringCheck.LABEL_LENGTH} characters or fewer.")
    label = form.cleaned_data["label"]
    check = queries.centering_check(item, visit)
    if check is None:
        message = "Saved with your first measured photo." if label else ""
    else:
        removed = check.label and not label
        save_label(check, label)
        message = "Label saved." if label else "Label removed." if removed else ""
    return _status(message)


def _status(message):
    """A new element each time, which restarts the fade in the stylesheet."""
    return HttpResponse(format_html("<span>{}</span>", message) if message else "")


def _checked_card(request, pk, visit):
    """(item, check) for a page about one check's real grade.

    A 404 for another user's card, or a check without both sides.
    """
    item = get_object_or_404(queries.collection_items(request.user), pk=pk)
    check = queries.centering_check(item, visit)
    if any(queries.saved_centering(check, s) is None for s in CenteringCheck.SIDES):
        raise Http404("That check doesn't have both sides.")
    return item, check


def _came_back_url(item, visit, next_url):
    url = reverse("came_back", args=[item.pk, visit])
    return f"{url}?{urlencode({'next': next_url})}"


@login_required
# Swiping back to it must show the grade just saved or removed.
@never_cache
@vary_on_headers("HX-Request")
def came_back(request, pk, visit):
    """Enter the grade one check's card really got.

    HTMX asks for the slab and the buttons again as a company or a grade is
    tapped, which saves nothing. Only posting the form saves.
    """
    item, check = _checked_card(request, pk, visit)
    standards = queries.centering_standards()
    form = RealGradeForm(request.POST or None, standards=standards)
    if request.method == "POST" and form.is_valid():
        save_real_grade(check, **form.cleaned_data)
        return redirect(_came_back_url(item, visit, _return_url(request)))

    saved = queries.saved_grade(check)
    context = {
        "item": item,
        "check": check,
        "visit": visit,
        "saved": saved,
        "problem": " ".join(e for errors in form.errors.values() for e in errors),
        "next": _return_url(request),
    } | _picker(request, saved, standards)
    if request.headers.get("HX-Request"):
        return render(request, "cards/_came_back_picker.html", context)
    context["record"] = _how_often(request.user, newest=NEWEST_GRADES)
    return render(request, "cards/came_back.html", context)


def _picker(request, saved, standards):
    """What the slab and the buttons show: what was just tapped or sent, else
    what's saved, else PSA with no grade.
    """
    companies = [c for c in GradingCompany if any(s.company == c for s in standards)]
    saved_value = None
    if saved:
        saved_value = (
            "lower" if saved.grade is None else real_grade.number(saved.grade)
        )
    sent = request.POST if request.method == "POST" else request.GET
    if "company" in sent:
        company, value = sent["company"], sent.get("grade", "")
    elif saved:
        company, value = saved.company, saved_value
    else:
        company, value = companies[0], ""
    if company not in companies:
        company, value = companies[0], ""

    choices = slab_choices(company, standards)
    chip = "?"
    for one, label, grade in choices:
        if one == value:
            lowest = min(s.grade for s in standards if s.company == company)
            chip = label if grade is not None else f"<{real_grade.number(lowest)}"
    return {
        "companies": [(c.label, c == company) for c in companies],
        "company": company,
        "chip": chip,
        "grades": [(one, label, one == value) for one, label, _ in choices],
        # The sentence is about the saved grade, so it goes with no other.
        "showing_saved": bool(saved)
        and (company, value) == (saved.company, saved_value),
    }


@login_required
@require_POST
def remove_grade(request, pk, visit):
    item, check = _checked_card(request, pk, visit)
    remove_real_grade(check)
    return redirect(_came_back_url(item, visit, _return_url(request)))


def _how_often(user, newest=None):
    """What _how_often.html shows about the user's graded cards, or None with
    none. newest is how many rows to list, if not all of them.
    """
    grades = list(queries.real_grades(user))
    if not grades:
        return None
    held, exact, total = real_grade.how_often(grade.outcome for grade in grades)
    samples = [grade.centering_check.is_sample for grade in grades]
    rows = grades[:newest]
    return {
        "held": held,
        "exact": exact,
        "total": total,
        "rows": rows,
        "more": total > len(rows),
        "any_sample": any(samples),
        "all_sample": all(samples),
    }


@login_required
@never_cache
def graded_cards(request):
    """Every card that came back, and how often the app was right."""
    context = {"record": _how_often(request.user)}
    return render(request, "cards/graded_cards.html", context)


@login_required
def add_card_search(request):
    context = {"can_read_photos": claude.is_set_up()}
    return render(request, "cards/add_card.html", context)


@login_required
@require_POST  # each reading costs money
def card_from_photo(request):
    """Read the card in an uploaded photo and list the cards it could be.

    Nothing is added here. Problems are still a 200, because HTMX doesn't display
    error responses.
    """
    photo, refusal = _photo(request, "front", is_demo(request.user))
    if photo is None:
        context = {"problem": refusal}
    else:
        context = _find_in_photo(request.user, photo)
    return render(request, "cards/_photo_reader.html", context)


def _find_in_photo(user, photo):
    """What _photo_reader.html shows for one photo."""
    if not claude.is_set_up():
        return {"problem": claude.NotSetUp.message}
    model = claude.DEFAULT_MODEL
    try:
        row = readings.start(user, model)
    except readings.LimitReached as limit:
        return {"problem": str(limit)}
    try:
        read = claude.read_card(photo, model)
    except claude.CardReaderError as error:
        readings.finish(row, error.input_tokens, error.output_tokens)
        return {"problem": str(error)}
    readings.finish(row, read.input_tokens, read.output_tokens)

    reading = read.reading
    if not reading.is_pokemon_card:
        return {
            "problem": "That doesn't look like a Pokémon card. Take or choose a "
            "photo of the front of one."
        }
    if not reading.in_english:
        return {
            "problem": "That card isn't in English. Slabworthy only has English "
            "cards."
        }
    # What was read fills the search boxes, so a misread is easy to fix.
    number, _ = identify.number_and_code(reading)
    context = {"read": {"name": reading.name, "number": number}}
    try:
        matches = identify.find_matches(reading)
    except tcgdex.TCGdexError:
        return context | {
            "problem": "Couldn't reach TCGdex to find the card. Try searching "
            "below in a moment."
        }
    if not matches:
        return context | {
            "problem": "No card matches what was read. Fix the name or number "
            "below, or take the photo again."
        }
    return context | {
        "best": matches[0],
        "others": matches[1:],
        "reprint_note": identify.has_original_and_reprint(matches),
    }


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
