from django.contrib import admin

from . import claude
from .models import (
    Card,
    CenteringStandard,
    CollectionItem,
    FlawRule,
    GradingFee,
    PhotoReading,
    PokemonType,
    PriceSnapshot,
)


@admin.register(PokemonType)
class PokemonTypeAdmin(admin.ModelAdmin):
    search_fields = ["name"]


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display = ["name", "set_name", "number", "rarity", "supertype"]
    list_filter = ["supertype", "types"]
    search_fields = ["name", "set_name", "tcgdex_id"]
    filter_horizontal = ["types"]


@admin.register(CollectionItem)
class CollectionItemAdmin(admin.ModelAdmin):
    list_display = ["card", "user", "variant", "condition", "quantity", "added_at"]
    list_filter = ["variant", "condition"]
    search_fields = ["card__name", "user__username"]
    autocomplete_fields = ["card"]


@admin.register(PriceSnapshot)
class PriceSnapshotAdmin(admin.ModelAdmin):
    list_display = ["card", "variant", "date", "price_usd"]
    list_filter = ["variant", "date"]
    search_fields = ["card__name", "card__tcgdex_id"]
    autocomplete_fields = ["card"]


@admin.register(CenteringStandard)
class CenteringStandardAdmin(admin.ModelAdmin):
    list_display = [
        "__str__",
        "front_limit",
        "front_one_way_limit",
        "back_limit",
        "date_checked",
    ]
    list_filter = ["company"]


@admin.register(FlawRule)
class FlawRuleAdmin(admin.ModelAdmin):
    list_display = ["company", "area", "flaw", "best_grade", "date_checked"]
    list_filter = ["company", "area"]

    @admin.display(description="answer", ordering="answer")
    def flaw(self, rule):
        return rule.answer_label


@admin.register(GradingFee)
class GradingFeeAdmin(admin.ModelAdmin):
    list_display = [
        "__str__",
        "fee",
        "max_card_value",
        "minimum_cards",
        "members_only",
        "turnaround",
        "is_open",
        "date_checked",
    ]
    list_filter = ["company", "is_open", "members_only"]


@admin.register(PhotoReading)
class PhotoReadingAdmin(admin.ModelAdmin):
    list_display = [
        "created_at",
        "user",
        "is_demo",
        "model",
        "input_tokens",
        "output_tokens",
        "cost_usd",
    ]
    list_filter = ["is_demo", "model", "created_at"]
    search_fields = ["user__username"]

    @admin.display(description="cost (USD)")
    def cost_usd(self, reading):
        if reading.input_tokens is None or reading.model not in claude.PRICES:
            return None  # shown as a dash
        cost = claude.cost(reading.model, reading.input_tokens, reading.output_tokens)
        return f"${cost:.4f}"

    # A record of what happened, so it isn't written by hand.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
