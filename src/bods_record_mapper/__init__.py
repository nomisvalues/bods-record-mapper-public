"""bods-record-mapper: neutral ownership records to BODS 0.4 statements with a provenance sidecar."""
from .errors import CanonicalError, MapperError, MappingError, PrivacyError
from .mapper import BODS_VERSION, MappingResult, map_record, map_records

__version__ = "0.1.0.dev0"
__all__ = ["BODS_VERSION", "CanonicalError", "MapperError", "MappingError", "MappingResult", "PrivacyError",
           "map_record", "map_records", "__version__"]
