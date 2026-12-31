from sqlalchemy.orm import configure_mappers

from src.persistence.models.user import User, UserRole
from src.persistence.models.agent import Agent
from src.persistence.models.owner import Owner
from src.persistence.models.province import Province
from src.persistence.models.sector import Sector
from src.persistence.models.amenity import Amenity, AmenityCategory
from src.persistence.models.property_amenity import PropertyAmenity
from src.persistence.models.report import PropertyReport, ReportReason, ReportStatus
from src.persistence.models.property import Property, PropertyType, OperationType, Currency, PropertyStatus
from src.persistence.models.property_image import PropertyImage
from src.persistence.models.favorite import Favorite
from src.persistence.models.alert import Alert

__all__ = [
    "User", "UserRole",
    "Agent",
    "Owner",
    "Province",
    "Sector",
    "Amenity", "AmenityCategory",
    "PropertyAmenity",
    "PropertyReport", "ReportReason", "ReportStatus",
    "Property", "PropertyType", "OperationType", "Currency", "PropertyStatus",
    "PropertyImage",
    "Favorite",
    "Alert",
]

# Crea ya User.owner y User.agent. Si no, existen solo después de la primera
# consulta, y un script que empiece por ellos falla.
configure_mappers()
