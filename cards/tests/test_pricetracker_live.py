"""One real lookup, costing 2 of the day's credits. Run it with: pytest --live"""

import pytest

from cards import pricetracker
from cards.models import CenteringStandard

CHARIZARD = 42382  # Base Set, TCGplayer's product ID


@pytest.mark.live
@pytest.mark.django_db
def test_the_price_tracker_still_answers_as_the_code_expects(request):
    if not request.config.getoption("--live"):
        pytest.skip("needs --live")
    # Ask only yes or no: an assert on the key itself would print it on failure.
    if not pricetracker.is_set_up():
        pytest.skip("needs PRICE_TRACKER_API_KEY")

    record = pricetracker.lookup(CHARIZARD)

    assert record["name"] == "Charizard"
    assert record["prices"]["primaryPrinting"] == "Holofoil"
    assert record["printingsAvailable"] == ["Holofoil"]
    psa10 = record["ebay"]["salesByGrade"]["psa10"]
    assert psa10["count"] > 0
    assert psa10["medianPrice"] > 0
    assert psa10["smartMarketPrice"]["price"] > 0
    assert psa10["smartMarketPrice"]["confidence"] in {"low", "medium", "high"}
    assert psa10["minPrice"] <= psa10["maxPrice"]
    assert "psa10" in record["ebay"]["smartPriceOutlierByGrade"]
    standards = list(CenteringStandard.objects.all())
    assert pricetracker.graded_prices(record, "holo", standards)
