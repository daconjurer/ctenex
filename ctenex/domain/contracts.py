from typing import NewType

# A contract's id, as stored in the contract registry (`metadata.contracts`). The
# registry is the source of truth for which contracts exist: the app builds its books,
# locks and ownership from it at startup, so onboarding a contract is data, not code.
ContractId = NewType("ContractId", str)

# The contracts the seed onboards by default (`persistence/seed.py`), named for the
# seed and the tests
UK_BL_MAR_25 = ContractId("UK-BL-MAR-25")
DE_BL_MAR_25 = ContractId("DE-BL-MAR-25")
UK_BL_Q2_25 = ContractId("UK-BL-Q2-25")
SEEDED_CONTRACTS = (UK_BL_MAR_25, DE_BL_MAR_25, UK_BL_Q2_25)
