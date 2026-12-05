"""Document content logging requires explicit opt-in."""
import logging
from configuration import Configuration


def log_content(label, value):
    if Configuration().read_env_boolean('LOG_CONTENT', False):
        logging.info('%s: %s', label, value)
