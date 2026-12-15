from lsff_utils.data_prep.strategies import Parameter


def make_parameters(tables, units):
    """A Parameter for each table, with the unit of the same name."""
    return {name: Parameter(table, units[name]) for name, table in tables.items()}
