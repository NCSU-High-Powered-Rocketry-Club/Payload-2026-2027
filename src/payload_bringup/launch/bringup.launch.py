"""Launch Xbox teleoperation and optional wheel encoder feedback."""

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    """Configure the nodes for Xbox teleoperation.

    Returns:
        Launch description for the joystick and drivetrain nodes.
    """
    config = get_package_share_directory("payload_bringup") + "/config"
    return LaunchDescription(
        [
            Node(
                package="joy_linux",
                executable="joy_linux_node",
                name="joy_linux_node",
                parameters=[f"{config}/joy.yaml"],
            ),
            Node(
                package="payload_drivetrain",
                executable="drivetrain_node",
                name="drivetrain",
            ),
        ]
    )
