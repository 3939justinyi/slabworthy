from django.contrib import admin

from .models import Card, CollectionItem, PokemonType, PriceSnapshot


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
