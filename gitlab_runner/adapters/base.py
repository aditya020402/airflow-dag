class BaseOperatorAdapter:
    """
    Contract every operator adapter must fulfill.

    validate_params  — raises ValueError if params are invalid/unsafe
    execute          — performs the action; returns a human-readable result string
                       dry_run=True must simulate without side effects
    """

    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run

    def validate_params(self, params: dict) -> None:
        raise NotImplementedError

    def execute(self, params: dict, timeout: int = 60) -> str:
        raise NotImplementedError
