import os

# Never write test data into the hub's real database (WP7)
os.environ.setdefault("HUB_DB_PATH", ":memory:")
