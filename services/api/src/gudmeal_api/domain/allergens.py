"""What a customer must not eat, matched with what is in a dish.

Both sides are free text: a customer types "peanut" or "groundnuts", a shop lists "peanuts", "nuts" or nothing at all.
So words are compared by what they stand for, and the dish's name, description and tags count too ("Groundnut soup"
whose shop listed nothing). In doubt it warns. It can never say that a dish is safe: only the shop knows that.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from .models import MenuItem

# The names of an allergen: what customers type and what shops list.
_NAMES = {
    "peanuts": "peanut, groundnut, ground nut, epa, gyada",
    "tree nuts": "tree nut, almond, cashew, walnut, hazelnut, pistachio, pecan, macadamia",
    "dairy": "dairy, milk, lactose, cheese, butter, yoghurt, yogurt, cream",
    "gluten": "gluten, wheat",
    "egg": "egg",
    "fish": "fish, stockfish, okporoko, panla, titus, mackerel, catfish, tilapia, croaker, sardine, tuna",
    "shellfish": "shellfish, crustacean, crayfish, shrimp, prawn, crab, lobster, periwinkle",
    "soya": "soya, soy, soybean, tofu, awara",
    "sesame": "sesame, beniseed, tahini",
}
# Words that may mean several: all of them count.
_VAGUE = {"nut": ("peanuts", "tree nuts"), "seafood": ("fish", "shellfish")}
# What is made with one, whatever the shop wrote (suya spice is ground with groundnuts).
_DISHES = {
    "peanuts": "suya, kilishi, yaji, kuli kuli",
    "gluten": "bread, burger, pizza, pasta, spaghetti, macaroni, noodle, indomie, shawarma, sandwich, meat pie, "
    "cake, doughnut, puff puff, chin chin, semovita, semo",
    "dairy": "pizza, milkshake, parfait, cheesecake",
    "egg": "mayonnaise, omelette",
}
# What sounds like one and is not.
_OTHER = {
    "coconut milk": "coconut",
    "coconut cream": "coconut",
    "soya milk": "soya",
    "soy milk": "soya",
    "almond milk": "almond",
    "peanut butter": "peanut",
    "groundnut butter": "groundnut",
    "shea butter": "shea",
    "cocoa butter": "cocoa",
    "butter bean": "bean",
    "tiger nut": "tigernut",
    "palm nut": "palmnut",
    "kola nut": "kolanut",
    "garden egg": "aubergine",
}
_NOT_IN_VEGAN = frozenset({"dairy", "egg", "fish", "shellfish"})
#: How the apps and Yummy start the note of one line of the order, in front of the customer's own words about it.
TOLD = "Allergies:"
#: What people answer who have none. It is no warning: a kitchen that sees "Allergy: no" every day stops looking.
_NONE = re.compile(
    r"((i|we) have |i am |i'm )?"
    r"(no|none|nope|nil|nothing|n/?a|not allergic|no (known |food )?allerg(y|ies))"
    r"( at all| to (anything|any food))?",
    re.IGNORECASE,
)
_FILLER = frozenset({"allergy", "allergic", "allergies", "the", "any", "all", "not", "none", "have", "food"})


@lru_cache(maxsize=8192)
def _plain(text: str) -> str:
    """Lower-case words without accents or plurals, with a space on both sides of each."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z]+", folded)
    singular = [re.sub(r"(?<=ch|sh|to)es$|(?<=[a-rt-z])s$", "", w) if len(w) > 3 else w for w in words]
    out = f" {' '.join(singular)} "
    for phrase, meant in _OTHER.items():
        out = out.replace(f" {phrase} ", f" {meant} ")
    return out


def _terms(*sources: dict[str, str]) -> dict[str, tuple[str, ...]]:
    return {
        group: tuple(_plain(term) for source in sources for term in source.get(group, "").split(",") if term)
        for group in _NAMES
    }


_BY_NAME = _terms(_NAMES)
_BY_DISH = _terms(_NAMES, _DISHES)


def _groups(text: str, terms: dict[str, tuple[str, ...]]) -> set[str]:
    found = {group for group, words in terms.items() if any(w in text for w in words)}
    for word, groups in _VAGUE.items():
        if f" {word} " in text:
            found.update(groups)
    return found


def told_in(note: str | None) -> list[str]:
    """What a customer says they are allergic to, in the note of a line of their order: after "Allergies:", where the checkout
    and a group order write it, or in words of their own ("I am allergic to nuts"). In doubt it is a warning."""
    parts = [part.strip() for part in (note or "").split(" · ") if "allerg" in part.lower()]
    said = [re.sub(r"^allerg(y|ies)\s*:\s*", "", part, flags=re.IGNORECASE) for part in parts]
    return [what for what in said if what and not _NONE.fullmatch(what.strip(" .,!"))]


def _meanings(word: str) -> set[str]:
    """The allergens a word stands for; one that is not known here stands for itself."""
    text = _plain(word)
    return _groups(text, _BY_NAME) or {w for w in text.split() if len(w) > 2 and w not in _FILLER}


@lru_cache(maxsize=8192)
def _told(text: str, dietary: tuple[str, ...]) -> frozenset[str]:
    """What a dish's own words say is in it, less what they say is not ("gluten-free", "without nuts", "vegan")."""
    plain = _plain(text)
    without = [*re.findall(r" (\w+) free(?= )", plain), *re.findall(r" (?:no|without) (\w+)(?= )", plain)]
    without += [w for d in dietary for w in re.findall(r" (\w+) free(?= )", _plain(d.replace("_", " ")))]
    free = {group for word in without for group in _meanings(word)}
    if " vegan " in plain or any(_plain(d) == " vegan " for d in dietary):
        free |= _NOT_IN_VEGAN
    return frozenset(_groups(plain, _BY_DISH) - free)


def found_in(avoid: Iterable[str], item: MenuItem, *, read_text: bool = True) -> list[str]:
    """Which of these allergies (in the customer's own words) this dish has, or may have. `read_text=False` goes by
    what the shop listed only: for products that are not food, "hand cream" says nothing about milk."""
    listed = {group for a in item.allergens for group in _meanings(a)}
    text = " · ".join([item.name, item.description, *item.tags]) if read_text else ""
    told = _told(text, tuple(item.dietary))
    plain = _plain(text)
    found = []
    for entry in avoid:
        for word in re.split(r"[,;/&+]|\band\b|\bor\b", entry, flags=re.IGNORECASE):
            means = _meanings(word)
            if means & listed or means & told or any(f" {m} " in plain for m in means - set(_NAMES)):
                found.append(word.strip())
    return list(dict.fromkeys(found))


def _diet(word: str) -> str:
    return " ".join(re.findall(r"[a-z]+", word.lower().replace("veggie", "vegetarian")))


def suits(diets: Iterable[str], item: MenuItem) -> bool:
    """Whether the shop marked this dish as right for all of these diets (vegan is also vegetarian)."""
    marked = {_diet(d) for d in item.dietary}
    if "vegan" in marked:
        marked.add("vegetarian")
    return all(_diet(d) in marked for d in diets if _diet(d))
