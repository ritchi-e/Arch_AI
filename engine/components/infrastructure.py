"""Compute, network and data-centre infrastructure components.

Physical/structural components (racks, power, cooling, regions, clusters) are not
on the request path. They group other components (via ``parent_id`` or
``contains`` edges) and feed the economics and capacity models.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from engine.components.base import BaseConfig, InfrastructureModel


class RegionConfig(BaseConfig):
    region: str = "us-east"
    deployment: Literal["cloud", "colocation", "owned"] = "cloud"
    pue: float | None = Field(None, ge=1, description="Override catalogue PUE")
    electricity_price_per_kwh: float | None = Field(None, ge=0)
    capacity_mw: float | None = Field(None, ge=0)


class RegionModel(InfrastructureModel):
    type = "datacenter_region"
    label = "Data-centre Region"
    category = "datacenter"
    icon = "map"
    is_group = True
    description = "Region / data-centre boundary. Children inherit its region for pricing, energy and failures."
    Config = RegionConfig


class ZoneConfig(BaseConfig):
    zone: str = "zone-a"


class ZoneModel(InfrastructureModel):
    type = "availability_zone"
    label = "Availability Zone"
    category = "datacenter"
    icon = "square-dashed"
    is_group = True
    description = "Failure domain inside a region."
    Config = ZoneConfig


class ClusterConfig(BaseConfig):
    node_count: int = Field(3, ge=1)
    node_instance_type: str = "general-8vcpu"
    control_plane_per_hour: float = 0.10


class KubernetesClusterModel(InfrastructureModel):
    type = "kubernetes_cluster"
    label = "Kubernetes Cluster"
    category = "compute"
    icon = "ship"
    is_group = True
    description = "Container orchestration boundary; group services inside it."
    Config = ClusterConfig


class PrivateNetworkConfig(BaseConfig):
    cidr: str = "10.0.0.0/16"


class PrivateNetworkModel(InfrastructureModel):
    type = "private_network"
    label = "Private Network"
    category = "network"
    icon = "shield"
    is_group = True
    description = "VPC / private network boundary."
    Config = PrivateNetworkConfig


class RackConfig(BaseConfig):
    capacity_kw: float = Field(15, gt=0)
    rack_units: int = Field(42, ge=1)
    monthly_cost: float = Field(1500, ge=0, description="Colocation space+power commitment")
    servers: int = Field(10, ge=0)
    server_power_w: float = Field(600, ge=0)


class ServerRackModel(InfrastructureModel):
    type = "server_rack"
    label = "Server Rack"
    category = "datacenter"
    icon = "server"
    is_group = True
    description = "Rack with power budget; contained servers count toward its kW load."
    Config = RackConfig


class GPURackConfig(RackConfig):
    capacity_kw: float = 40
    servers: int = 4
    server_power_w: float = 10_200
    gpu_model: str = "H100-SXM"
    gpus_per_server: int = 8
    monthly_cost: float = 4000


class GPURackModel(InfrastructureModel):
    type = "gpu_rack"
    label = "GPU Rack"
    category = "datacenter"
    icon = "cpu"
    is_group = True
    description = "High-density GPU rack (liquid or rear-door cooling typical above ~30 kW)."
    Config = GPURackConfig


class StorageRackConfig(RackConfig):
    capacity_tb: float = 2000
    server_power_w: float = 800


class StorageRackModel(InfrastructureModel):
    type = "storage_rack"
    label = "Storage Rack"
    category = "datacenter"
    icon = "hard-drive"
    is_group = True
    description = "Storage servers; capacity and power."
    Config = StorageRackConfig


class NetworkRackConfig(RackConfig):
    servers: int = 4
    server_power_w: float = 450


class NetworkRackModel(InfrastructureModel):
    type = "network_rack"
    label = "Network Rack"
    category = "datacenter"
    icon = "router"
    is_group = True
    description = "Switching and routing equipment."
    Config = NetworkRackConfig


class PDUConfig(BaseConfig):
    capacity_kw: float = Field(20, gt=0)
    efficiency: float = Field(0.98, gt=0, le=1)
    price: float = 3000


class PDUModel(InfrastructureModel):
    type = "pdu"
    label = "Power Distribution Unit"
    category = "datacenter"
    icon = "plug"
    description = "Distributes power to racks; conversion losses count toward facility energy."
    Config = PDUConfig


class UPSConfig(BaseConfig):
    capacity_kw: float = Field(500, gt=0)
    efficiency: float = Field(0.95, gt=0, le=1)
    runtime_min: float = 10
    price: float = 150_000


class UPSModel(InfrastructureModel):
    type = "ups"
    label = "UPS"
    category = "datacenter"
    icon = "battery"
    description = "Uninterruptible power supply; efficiency losses and ride-through capacity."
    Config = UPSConfig


class CoolingConfig(BaseConfig):
    cooling_type: Literal["air", "rear_door", "direct_liquid", "immersion"] = "air"
    capacity_kw: float = Field(1000, gt=0)
    cop: float = Field(4.0, gt=0, description="Coefficient of performance: kW heat removed per kW consumed")
    price: float = 500_000


class CoolingModel(InfrastructureModel):
    type = "cooling_system"
    label = "Cooling System"
    category = "datacenter"
    icon = "snowflake"
    description = "Removes IT heat; consumes IT_kW / COP of electrical power."
    Config = CoolingConfig


class NetworkGearConfig(BaseConfig):
    ports: int = 48
    bandwidth_gbps: float = 100
    power_w: float = 350
    price: float = 15_000


class InfiniBandModel(InfrastructureModel):
    type = "infiniband"
    label = "InfiniBand / GPU Interconnect"
    category = "network"
    icon = "cable"
    description = "High-speed GPU fabric (multi-node tensor/pipeline parallelism, training)."
    Config = NetworkGearConfig
    defaults = {"bandwidth_gbps": 400, "ports": 64, "power_w": 1500, "price": 40_000}


class NICModel(InfrastructureModel):
    type = "network_interface"
    label = "Network Interface"
    category = "network"
    icon = "ethernet-port"
    description = "Server NIC (bandwidth and power accounting)."
    Config = NetworkGearConfig
    defaults = {"ports": 2, "bandwidth_gbps": 100, "power_w": 25, "price": 1200}


class TrainingConfig(BaseConfig):
    gpu_model: str = "H100-SXM"
    gpu_count: int = Field(64, ge=1)
    utilisation: float = Field(0.85, ge=0, le=1)
    hours_per_day: float = Field(24, ge=0, le=24)
    hosting: Literal["cloud_rental", "self_hosted"] = "cloud_rental"


class TrainingWorkloadModel(InfrastructureModel):
    type = "training_workload"
    label = "Training Workload"
    category = "ai"
    icon = "dumbbell"
    description = "Background GPU training job: consumes GPU-hours, power and budget (not request-driven)."
    Config = TrainingConfig
