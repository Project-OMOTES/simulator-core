#  Copyright (c) 2023. Deltares & TNO
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Module containing classes to be able to interact with esdl objects."""

import logging
from typing import Any

import pandas as pd
from esdl import esdl

from omotes_simulator_core.adapter.transforms.string_to_esdl import (
    OmotesAssetLabels,
    StringEsdlAssetMapper,
)
from omotes_simulator_core.adapter.transforms.transform_utils import Port, PortType, sort_ports
from omotes_simulator_core.entities.assets.asset_defaults import PRIMARY, SECONDARY
from omotes_simulator_core.entities.assets.controller.profile_interpolation import (
    ProfileInterpolationMethod,
    ProfileSamplingMethod,
)
from omotes_simulator_core.entities.assets.controller.temperature_data import (
    Temperatures,
    celcius_to_kelvin,
)
from omotes_simulator_core.entities.utility.database_reader import get_data_from_profile

logger = logging.getLogger(__name__)

SUPPLY_SIDE = "Supply"
RETURN_SIDE = "Return"

"""These labels are used to identify consumer-like assets, which take in supply water at their
in port and deliver return water at their out port."""
CONSUMER_LIKE_LABELS = (
    OmotesAssetLabels.CONSUMER,
    OmotesAssetLabels.ATES,
    OmotesAssetLabels.STORAGE,
)
"""These labels are used to identify producer-like assets, which take in return water at their
in port and deliver supply water at their out port."""
PRODUCER_LIKE_LABELS = (
    OmotesAssetLabels.PRODUCER,
    OmotesAssetLabels.GEOTHERMAL,
    OmotesAssetLabels.GAS_HEATER,
    OmotesAssetLabels.ELECTRIC_BOILER,
    OmotesAssetLabels.RESIDUAL_HEAT,
)
"""These labels are used to identify heat transfer assets, which have four ports and two sides. The
primary side is consumer-like and the secondary side is producer-like.
The air to water heat pump is modelled as producer, it is separated based on the number of ports."""
FOUR_PORT_LIKE_LABELS = (
    OmotesAssetLabels.HEAT_EXCHANGER,
    OmotesAssetLabels.HEAT_PUMP,
)


class EsdlAssetObject:
    """
    Class to hold an esdl asset and convert it to local class objects.

    Conversion is done based on the classes in the CONVERSION_DICT.
    """

    esdl_asset: esdl.Asset

    def __init__(self, asset: esdl.Asset) -> None:
        """
        Constructor for EsdlAssetObject class.

        :param asset, esdl.Asset: PyEsdl Asset object
        """
        self.esdl_asset = asset

    def get_name(self) -> str:
        """Get the name of the asset."""
        return str(self.esdl_asset.name)

    def get_id(self) -> str:
        """Get the id of the asset."""
        return str(self.esdl_asset.id)

    def get_strategy_priority(self) -> int | None:
        """Get the control strategy priority value."""
        if hasattr(self.esdl_asset.controlStrategy, "priority"):
            return int(self.esdl_asset.controlStrategy.priority)
        else:
            return 1

    def get_state(self) -> str:
        """Get state of the asset.

        The options for the asset's state are ENABLED, DISABLED and OPTIONAL. The simulator
        will only use assets that have an ENABLED state.
        """
        return str(self.esdl_asset.state)

    def get_property(self, esdl_property_name: str, default_value: Any) -> Any:
        """Get property value from the esdl_asset based on the 'ESDL' name.

        :param esdl_property_name: The name of the property in the ESDL asset.
        :param default_value: The default value to return if the property has no value.
        :return: Value of the property from the ESDL or the default value if not found.
        """
        # ESDL .eIsSet can be used to check if the property is set.
        if not self.esdl_asset.eIsSet(esdl_property_name):
            # Send message to logger
            logger.warning(
                f"Property {esdl_property_name} is not set for: {self.esdl_asset.name}."
                + f"Returning default value: {default_value}.",
                extra={"esdl_object_id": self.get_id()},
            )
            return default_value
        else:
            return getattr(self.esdl_asset, esdl_property_name, default_value)

    def get_profile(self) -> pd.DataFrame:
        """Get the profile of the asset's ports.

        Output profiles are skipped, and the first input profile found is returned.
        If no profile is found, a ValueError is raised.
        """
        for esdl_port in self.esdl_asset.port:
            if esdl_port.profile:
                for profile in esdl_port.profile:
                    # We skip all profiles labeled as OUTPUT.
                    if profile.profileType == esdl.ProfileTypeEnum.OUTPUT:
                        continue
                    return get_data_from_profile(profile)
        logger.error(
            f"No profile found for asset: {self.esdl_asset.name}",
            extra={"esdl_object_id": self.get_id()},
        )
        raise ValueError(f"No profile found for asset: {self.esdl_asset.name}")

    def get_out_port_profile(self) -> pd.DataFrame:
        """Get the profile of the asset's out ports."""
        for port in self.esdl_asset.port:
            if isinstance(port, esdl.OutPort) and port.profile.items:
                for profile in port.profile:
                    if profile.field == "Heat_flow":
                        return get_data_from_profile(profile)
        logger.error(
            f"No profile found for asset: {self.esdl_asset.name}",
            extra={"esdl_object_id": self.get_id()},
        )
        raise ValueError(f"No profile found at out port for asset: {self.esdl_asset.name}")

    def get_constraint_max_profile(self) -> pd.DataFrame:
        """Get the profile from the asset's maximum constraint."""
        for constraint in self.esdl_asset.constraint:
            if constraint.maximum:
                profile = constraint.maximum
            else:
                return pd.DataFrame()
        return get_data_from_profile(profile)

    def get_sampling_method(self) -> ProfileSamplingMethod:
        """Get the interpolation method of the asset."""
        # TODO: Get sampling method from ESDL properties if available
        return ProfileSamplingMethod.DEFAULT

    def get_interpolation_method(self) -> ProfileInterpolationMethod:
        """Get the interpolation method of the asset."""
        # TODO: Get interpolation method from ESDL properties if available
        return ProfileInterpolationMethod.DEFAULT

    def get_temperature(self, port_type: str, temp_type: str) -> float:
        """Get the temperature of the port."""
        for esdl_port in self.esdl_asset.port:
            if isinstance(esdl_port, self.get_port_type(port_type)):
                if temp_type == "Supply":
                    return float(esdl_port.carrier.supplyTemperature) + 273.15
                elif temp_type == "Return":
                    return float(esdl_port.carrier.returnTemperature) + 273.15
        logger.error(
            f"No port found with temperature type: {temp_type} for asset: {self.esdl_asset.name}",
            extra={"esdl_object_id": self.get_id()},
        )
        raise ValueError(
            f"No port found with temperature type: {temp_type} for asset: {self.esdl_asset.name}"
        )

    def get_temperature_port(self, port_id: str, temp_type: str) -> float:
        """Return the temperature of the port."""
        for esdl_port in self.esdl_asset.port:
            if esdl_port.id == port_id:
                if temp_type == "Supply":
                    return float(celcius_to_kelvin(esdl_port.carrier.supplyTemperature))
                elif temp_type == "Return":
                    return float(celcius_to_kelvin(esdl_port.carrier.returnTemperature))
                logger.error(f"Unknown temperature type: {temp_type}")
                raise ValueError(f"Unknown temperature type: {temp_type}")
        logger.error(
            f"No port found with id: {port_id} for asset: {self.esdl_asset.name}",
            extra={"esdl_object_id": self.get_id()},
        )
        raise ValueError(f"No port found with id: {port_id} for asset: {self.esdl_asset.name}")

    def get_temperatures_asset(self, side: str | None = None) -> Temperatures:
        """Get the inflow and outflow temperature of an asset."""
        producer_types = [
            OmotesAssetLabels.PRODUCER,
            OmotesAssetLabels.GAS_HEATER,
            OmotesAssetLabels.ELECTRIC_BOILER,
        ]

        if self.get_esdl_type() == OmotesAssetLabels.CONSUMER:
            temperatures = Temperatures(
                in_flow=self.get_temperature("In", "Supply"),
                out_flow=self.get_temperature("Out", "Return"),
            )
        elif self.get_esdl_type() in producer_types:
            temperatures = Temperatures(
                in_flow=self.get_temperature("In", "Return"),
                out_flow=self.get_temperature("Out", "Supply"),
            )

        elif self.get_esdl_type() == OmotesAssetLabels.ATES:
            temperatures = Temperatures(
                in_flow=self.get_temperature("Out", "Return"),
                out_flow=self.get_temperature("In", "Supply"),
            )

        elif self.get_esdl_type() == OmotesAssetLabels.STORAGE:
            temperatures = Temperatures(
                in_flow=self.get_temperature("In", "Return"),
                out_flow=self.get_temperature("Out", "Supply"),
            )
        elif (self.get_esdl_type() == OmotesAssetLabels.HEAT_EXCHANGER) | (
            self.get_esdl_type() == OmotesAssetLabels.HEAT_PUMP
        ):
            ports = self.get_port_ids()
            if side == PRIMARY:
                self.get_temperature_port(port_id=ports[0], temp_type="Supply")
                temperatures = Temperatures(
                    in_flow=self.get_temperature_port(port_id=ports[0], temp_type="Supply"),
                    out_flow=self.get_temperature_port(port_id=ports[1], temp_type="Return"),
                )
            elif side == SECONDARY:
                temperatures = Temperatures(
                    in_flow=self.get_temperature_port(port_id=ports[2], temp_type="Return"),
                    out_flow=self.get_temperature_port(port_id=ports[3], temp_type="Supply"),
                )
            else:
                logger.error(
                    f"Unknown side: {side} for heat exchange asset: {self.esdl_asset.name}"
                )
                raise ValueError(
                    f"Unknown side: {side} for heat exchange asset: {self.esdl_asset.name}"
                )
        else:
            logger.error(f"Unknown esdl type for temperatures: {self.esdl_asset.name}")
            raise ValueError(f"Unknown esdl type for temperatures: {self.esdl_asset.name}")
        return temperatures

    def get_port_side(self, port_id: str) -> str | None:
        """Return whether the given port lies on the supply or the return side of the network.

        Consumer-like assets (consumers, ATES, storage) take in supply water at their in port and
        deliver return water at their out port. Producer-like assets do the opposite. For heat
        transfer assets with four ports the primary side is consumer-like and the secondary side
        is producer-like. For all other assets (e.g. pipes and joints) None is returned.

        :param str port_id: Id of the port to classify.
        :return: SUPPLY_SIDE, RETURN_SIDE or None when the side cannot be derived from the asset.
        """
        try:
            esdl_type = self.get_esdl_type()
        except NotImplementedError:
            return None
        port = next((p for p in self.esdl_asset.port if p.id == port_id), None)
        if port is None:
            raise ValueError(f"No port found with id: {port_id} for asset: {self.esdl_asset.name}")
        is_in_port = isinstance(port, esdl.InPort)
        if esdl_type in CONSUMER_LIKE_LABELS:
            return SUPPLY_SIDE if is_in_port else RETURN_SIDE
        if esdl_type in PRODUCER_LIKE_LABELS or (self.is_air_to_water_heat_pump()):
            return RETURN_SIDE if is_in_port else SUPPLY_SIDE
        if esdl_type in FOUR_PORT_LIKE_LABELS:
            # Sorted port order: primary in, primary out, secondary in, secondary out.
            port_index = self.get_port_ids().index(port_id)
            return SUPPLY_SIDE if port_index in (0, 3) else RETURN_SIDE
        return None

    def is_air_to_water_heat_pump(self) -> bool:
        """Check if the asset is an air-to-water heat pump."""
        return (
            self.get_esdl_type() == OmotesAssetLabels.HEAT_PUMP
            and self.get_number_of_ports() == 2
        )

    def get_port_carrier_temperatures(self, port_id: str) -> tuple[float | None, float | None]:
        """Return the supply and return temperature [K] of the carrier of the given port.

        :param str port_id: Id of the port.
        :return: Tuple of supply and return temperature, None for a temperature that is not set.
        """
        for esdl_port in self.esdl_asset.port:
            if esdl_port.id == port_id:
                carrier = esdl_port.carrier
                temperatures: list[float | None] = []
                for attribute in ("supplyTemperature", "returnTemperature"):
                    if (
                        carrier is not None
                        and hasattr(carrier, attribute)
                        and carrier.eIsSet(attribute)
                    ):
                        temperatures.append(float(celcius_to_kelvin(getattr(carrier, attribute))))
                    else:
                        temperatures.append(None)
                return temperatures[0], temperatures[1]
        raise ValueError(f"No port found with id: {port_id} for asset: {self.esdl_asset.name}")

    def is_pass_through_asset(self) -> bool:
        """Check if the asset keeps the supply/return side of its ports (e.g. pipe or joint)."""
        return isinstance(self.esdl_asset, esdl.Transport) and not self.is_heat_transfer_asset()

    def get_port_ids(self) -> list[str]:
        """Returns a sorted list of the port ids of the asset."""
        list_of_ports = sort_ports(
            [
                Port(
                    port.id,
                    port.name,
                    PortType.IN if isinstance(port, esdl.InPort) else PortType.OUT,
                )
                for port in self.esdl_asset.port
            ]
        )
        return list_of_ports

    def get_port_type(self, port_type: str) -> type[esdl.Port]:
        """Get the port type of the port."""
        if port_type == "In":
            return esdl.InPort  # type: ignore [no-any-return]
        elif port_type == "Out":
            return esdl.OutPort  # type: ignore [no-any-return]
        else:
            logger.error(
                f"Port type not recognized: {port_type} for asset: {self.esdl_asset.name}",
                extra={"esdl_object_id": self.get_id()},
            )
            raise ValueError(f"Port type not recognized: {port_type}")

    def get_marginal_costs(self) -> float:
        """Get the marginal costs of the asset."""
        if self.esdl_asset.costInformation is None:
            logger.warning(
                f"No cost information found for asset, Marginal costs set to 0 for: "
                f"{self.esdl_asset.name}",
                extra={"esdl_object_id": self.get_id()},
            )
            return 0
        if self.esdl_asset.costInformation.marginalCosts is None:
            logger.warning(
                f"No marginal costs found for asset, Marginal costs set to 0 for: "
                f"{self.esdl_asset.name}",
                extra={"esdl_object_id": self.get_id()},
            )
            return 0
        return float(self.esdl_asset.costInformation.marginalCosts.value)

    def get_number_of_ports(self) -> int:
        """Get the number of ports of the asset."""
        number_of_ports = len(self.esdl_asset.port)

        return number_of_ports

    def get_connected_assets(self, port_id: str) -> list[str]:
        """Get the connected assets of the asset."""
        connected_assets = []
        for esdl_port in self.esdl_asset.port:
            if esdl_port.id == port_id:
                for connection in esdl_port.connectedTo:
                    connected_assets.append(connection.energyasset.id)
                return connected_assets
        raise ValueError(f"No port found with id: {port_id} for asset: {self.esdl_asset.name}")

    def is_heat_transfer_asset(self) -> bool:
        """Check if the asset is a heat exchange asset."""
        return isinstance(self.esdl_asset, esdl.HeatPump) or isinstance(
            self.esdl_asset, esdl.HeatExchange
        )

    def has_profile(self) -> bool:
        """Checks if an asset has a profile assigned to any of its ports."""
        for esdl_port in self.esdl_asset.port:
            if esdl_port.profile:
                return True
        return False

    def has_out_optimizer_profile(self) -> bool:
        """Checks if an asset has an optimizer profile assigned to its out port."""
        for port in self.esdl_asset.port:
            if isinstance(port, esdl.OutPort) and port.profile.items:
                # There is a profile on the out port
                for profile in port.profile:
                    if (
                        hasattr(profile, "dataSource")
                        and hasattr(profile.dataSource, "name")
                        and profile.dataSource.name == "Optimizer"
                    ):
                        return True
        return False

    def has_constraint(self) -> bool:
        """Checks if an asset has a constraint assigned to it."""
        if self.esdl_asset.constraint.items:
            return True
        else:
            return False

    def get_esdl_type(self) -> str:
        """Returns the ESDL type of the asset as a string."""
        return StringEsdlAssetMapper().to_entity(type(self.esdl_asset))
