from ctenex.core.utils.filter_sort import BaseFilterParams


class ContractFilterParams(BaseFilterParams):
    """Filter parameters for contracts."""

    contract_id: str | None = None
