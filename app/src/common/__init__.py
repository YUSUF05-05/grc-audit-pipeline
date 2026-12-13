"""Application code shared by multiple workers."""

from .dataset import DATASET_PATH, load_document
from .rating import max_impact, score_to_rating

__all__ = ("DATASET_PATH", "load_document", "max_impact", "score_to_rating")
