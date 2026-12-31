import pytest

from src.persistence.repositories.property_search import MAX_TERMS, search_terms


@pytest.mark.parametrize("query, expected", [
    ("Apartamentos en NACO", ["apartamento", "naco"]),
    ("Samaná", ["samana"]),
    ("  casa,  con piscina!! ", ["casa", "piscina"]),
    ("La Vega", ["vega"]),
    ("la", ["la"]),
    ("100%_x", ["100", "x"]),
    ("%%% ___", []),
    ("naco naco", ["naco"]),
])
def test_search_terms(query, expected):
    assert search_terms(query) == expected


def test_limits_number_of_terms():
    assert len(search_terms(" ".join(f"palabra{i}" for i in range(50)))) == MAX_TERMS
