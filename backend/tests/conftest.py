"""Legacy unit fixtures use isolated single-user apps. Portal tests opt in explicitly."""
import os

os.environ["ACCOUNT_MODE"] = "false"
