"""Data providers. Each one returns (posts, comments) in the shared schema.

Every provider is an *authorised* access path:
  * ApifyProvider   - licensed third-party data provider (Apify actors, no LinkedIn login/cookies used by us)
  * ManualProvider  - user-exported / manually supplied posts + comments (JSON or CSV)
  * TestDatasetProvider - clearly labelled synthetic test dataset (offline demo only)
"""
from .base import DataProvider, ProviderError
from .apify import ApifyProvider
from .manual import ManualProvider
from .test_dataset import TestDatasetProvider

__all__ = ["DataProvider", "ProviderError", "ApifyProvider", "ManualProvider", "TestDatasetProvider"]
