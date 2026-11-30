"""Launch Xbox teleoperation and optional wheel encoder feedback."""

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description() -> LaunchDescription:
    """Build the launch description."""
    config = get_package_share_directory("payload_bringup") + "/config"
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "enable_encoders",
                default_value="false",
                description="Enable drivetrain encoder polling after configuring its wiring.",
            ),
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
                parameters=[
                    f"{config}/drivetrain.yaml",
                    {
                        "enable_encoders": ParameterValue(
                            LaunchConfiguration("enable_encoders"), value_type=bool
                        )
                    },
                ],
            ),
        ]
    )
