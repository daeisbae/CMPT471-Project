from __future__ import annotations

from pathlib import Path

from diagrams import Cluster, Diagram
from diagrams.generic.network import Switch
from diagrams.onprem.client import Client
from diagrams.onprem.compute import Server
from diagrams.onprem.network import HAProxy


OUTPUT_BASE = Path(__file__).resolve().with_name("topology")


def main() -> None:
    with Diagram(
        "Adaptive Layer 4 Load Balancer Topology",
        filename=str(OUTPUT_BASE),
        outformat="png",
        direction="LR",
        curvestyle="ortho",
        show=False,
    ):
        with Cluster("Clients"):
            c1 = Client("c1\n10.0.0.11")
            c2 = Client("c2\n10.0.0.12")

        switch = Switch("sw0")
        load_balancer = HAProxy("lb\n10.0.0.10:9000")

        with Cluster("Backends"):
            s1 = Server("s1\n10.0.0.21:9001")
            s2 = Server("s2\n10.0.0.22:9002")
            s3 = Server("s3\n10.0.0.23:9003")

        c1 - switch
        c2 - switch
        load_balancer - switch
        switch - s1
        switch - s2
        switch - s3


if __name__ == "__main__":
    main()
