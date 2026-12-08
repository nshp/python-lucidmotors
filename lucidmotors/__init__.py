"""The Lucid Motors mobile app API"""

from __future__ import annotations
from typing import Optional, Any, Callable, TypeVar, Awaitable
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from grpc.aio import ClientCallDetails, UnaryUnaryCall
from google.protobuf.internal.enum_type_wrapper import EnumTypeWrapper
from google.protobuf.timestamp_pb2 import Timestamp
from base64 import b64encode

from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception
from async_lru import alru_cache
from grpc import RpcError, StatusCode

import uuid
import grpc
import grpc.aio
import logging

from .const import MOBILE_API_REGIONS, Region
from .exceptions import APIError, APIValueError

from .gen import (
    login_session_pb2,
    login_session_pb2_grpc,
    user_profile_service_pb2,
    user_profile_service_pb2_grpc,
    trip_service_pb2,
    trip_service_pb2_grpc,
    vehicle_state_service_pb2,
    vehicle_state_service_pb2 as VSS,
    vehicle_state_service_pb2_grpc,
    charging_service_pb2,
    charging_service_pb2_grpc,
    salesforce_service_pb2,
    salesforce_service_pb2_grpc,
    sentry_service_pb2,
    sentry_service_pb2_grpc,
)
from .gen.login_session_pb2 import NotificationChannelType
from .gen.user_profile_service_pb2 import UserProfile
from .gen.vehicle_state_service_pb2 import (
    AccessLevel,
    Model,
    ModelVariant,
    PaintColor,
    Look,
    Wheels,
    SubscriptionStatus,
    ChargingSubscription,
    ChargingAccountStatus,
    ChargingVendor,
    ChargingAccount,
    ChargingSchedule,
    Edition,
    BatteryType,
    Interior,
    SpecialIdentifiers,
    Reservation,
    StrutType,
    RoofType,
    VehicleConfig,
    WarningState,
    BatteryPreconStatus,
    BatteryState,
    PowerState,
    CabinState,
    LockState,
    DoorState,
    WalkawayState,
    AccessRequest,
    BodyState,
    LightAction,
    ChassisState,
    ChargeState,
    ChargeAction,
    ScheduledChargeState,
    ScheduledChargeUnavailableState,
    EnergyType,
    ChargingState,
    Location,
    Gps,
    UpdateState,
    SoftwareUpdate,
    AlarmStatus,
    AlarmMode,
    AlarmState,
    CloudConnectionState,
    KeylessDrivingState,
    HvacPower,
    DefrostState,
    HvacPreconditionStatus,
    HvacState,
    DriveMode,
    PrivacyMode,
    GearPosition,
    SharedTripState,
    MobileAppReqState,
    TcuState,
    LteType,
    InternetStatus,
    TcuInternetState,
    VehicleState,
    Vehicle,
    GetDocumentInfoResponse,
    DocumentInfo,
    DocumentType,
    WindowSwitchState,
    WindowPositionStatus,
    AllWindowPosition,
    SeatClimateMode,
    MaxACState,
    SteeringHeaterStatus,
    SteeringWheelHeaterLevel,
    CreatureComfortMode,
    FrontSeatsHeatingAvailability,
    FrontSeatsVentilationAvailability,
    SecondRowHeatedSeatsAvailability,
    RearSeatConfig,
    HeatedSteeringWheelAvailability,
    TcuDownloadStatus,
    SoftwareDownloadStatus,
    SoftwareDownloadInterface,
    BatteryCellType,
    BatteryPackType,
    KeyfobBatteryStatus,
    MirrorFoldState,
    LivingObjectDetectionStatus,
    UnattendedOccupantDetectionStatus,
    WelcomeAction,
    TirePressureSensorDefective,
    MobileDischargingCommand,
    ChargingSessionRestartAllowed,
    EaPncStatus,
    AcOutletUnavailableReason,
    MobileChargingControlRequestEnum,
    FastChargingPreConditionRequestEnum,
    ChargeNotification,
    HvacKeepClimateCondition,
    UpdateAvailability,
    SoftwareRollbackState,
    KeepClimateStatus,
    SyncSet,
    RearWindowHeatingStatus,
    HvacLimited,
    MpbFaultStatus,
    PowertrainMessage,
    PowertrainNotifyStatus,
    GeneralChargeStatus,
    SentryEnablementState,
    SentryThreat,
    SentryUsbDriveStatus,
    EnhancedDeterrenceState,
    SentryRemoteAlarmState,
    FactoryResetState,
    AirSuspensionLevelStatus,
    RideHeightStatus,
    LowPowerModeStatus,
    DoorLocation,
    DischargeCommand,
    PanicAlarmAction,
    PhoneAsKeyStatus,
)
from .gen.charging_service_pb2 import (
    DateTime,
    Unknown,
    ImageCategory,
    Image,
    Operator,
    ChargingStatus,
    ConnectorType,
    ConnectorFormat,
    PowerType,
    Connector,
    ChargingSession,
    OpeningTimes,
    ChargingLocation,
    FeeName,
    FeeType,
    Fee,
    ChargingDataRecord,
)
from .gen.trip_service_pb2 import (
    WaypointType,
    Waypoint,
    Trip,
)
from .gen.salesforce_service_pb2 import (
    ReferralHistory,
    MemberAttributes,
    ReferralData,
)
from .gen.sentry_service_pb2 import (
    SentryModeState,
    GetEventResponse,
    GetEventsResponse,
)

__version__ = "1.4.2"

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class OtaVersion:
    """One entry of a vehicle's OTA version history."""

    version: str
    """Software version, e.g. '3.1.51'."""

    update_time: datetime
    """When Lucid recorded the version, timezone-aware UTC."""


T = TypeVar('T')


async def _check_for_api_error(coroutine: Awaitable[T]) -> T:
    """Transform gRPC errors into APIErrors."""
    try:
        return await coroutine
    except grpc.aio.AioRpcError as exc:
        raise APIError(exc.code(), exc.details(), exc.debug_error_string()) from None


def enum_to_str(enum_type: EnumTypeWrapper, value: int) -> str:
    match (enum_type, value):
        case (
            (VSS.AlarmMode, AlarmMode.ALARM_MODE_UNKNOWN)
            | (VSS.AlarmStatus, AlarmStatus.ALARM_STATUS_UNKNOWN)
            | (VSS.Model, Model.MODEL_UNKNOWN)
            | (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_UNKNOWN)
            | (VSS.PaintColor, PaintColor.PAINT_COLOR_UNKNOWN)
            | (VSS.Look, Look.LOOK_UNKNOWN)
            | (VSS.Wheels, Wheels.WHEELS_UNKNOWN)
            | (VSS.PowerState, PowerState.POWER_STATE_UNKNOWN)
            | (VSS.EnergyType, EnergyType.ENERGY_TYPE_UNKNOWN)
            | (VSS.DriveMode, DriveMode.DRIVE_MODE_UNKNOWN)
            | (VSS.GearPosition, GearPosition.GEAR_UNKNOWN)
            | (
                VSS.TcuDownloadStatus,
                TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_UNKNOWN,
            )
        ):
            return "Unknown"

        case (VSS.AlarmMode, AlarmMode.ALARM_MODE_ON):
            return "On"
        case (VSS.AlarmMode, AlarmMode.ALARM_MODE_OFF):
            return "Off"
        case (VSS.AlarmMode, AlarmMode.ALARM_MODE_SILENT):
            return "Silent"

        case (VSS.AlarmStatus, AlarmStatus.ALARM_STATUS_DISARMED):
            return "Disarmed"
        case (VSS.AlarmStatus, AlarmStatus.ALARM_STATUS_ARMED):
            return "Armed"

        case (VSS.Model, Model.MODEL_AIR):
            return "Air"
        case (VSS.Model, Model.MODEL_GRAVITY):
            return "Gravity"

        case (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_DREAM_EDITION):
            return "Dream Edition"
        case (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_GRAND_TOURING):
            return "Grand Touring"
        case (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_TOURING):
            return "Touring"
        case (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_PURE):
            return "Pure"
        case (VSS.ModelVariant, ModelVariant.MODEL_VARIANT_SAPPHIRE):
            return "Sapphire"

        case (VSS.PaintColor, PaintColor.PAINT_COLOR_EUREKA_GOLD):
            return "Eureka Gold"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_STELLAR_WHITE):
            return "Stellar White"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_INFINITE_BLACK):
            return "Infinite Black"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_COSMOS_SILVER):
            return "Cosmos Silver"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_QUANTUM_GREY):
            return "Quantum Grey"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_ZENITH_RED):
            return "Zenith Red"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_FATHOM_BLUE):
            return "Fathom Blue"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_CUSTOM):
            return "Custom"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_SAPPHIRE_BLUE):
            return "Sapphire Blue"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_LUNAR_TITANIUM):
            return "Lunar Titanium"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_AURORA_GREEN):
            return "Aurora Green"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_SUPERNOVA_BRONZE):
            return "Supernova Bronze"
        case (VSS.PaintColor, PaintColor.PAINT_COLOR_GLOSS_BLACK_PRIMARY):
            return "Gloss Black Primary"

        case (VSS.Look, Look.LOOK_PLATINUM):
            return "Platinum"
        case (VSS.Look, Look.LOOK_STEALTH):
            return "Stealth"
        case (VSS.Look, Look.LOOK_SAPPHIRE):
            return "Sapphire"
        case (VSS.Look, Look.LOOK_SURFRIDER):
            return "Surfrider"
        case (VSS.Look, Look.LOOK_BASE):
            return "Base"

        case (VSS.Wheels, Wheels.WHEELS_DREAM):
            return "Dream"
        case (VSS.Wheels, Wheels.WHEELS_BLADE):
            return "Blade"
        case (VSS.Wheels, Wheels.WHEELS_LITE):
            return "Lite"
        case (VSS.Wheels, Wheels.WHEELS_RANGE):
            return "Range"
        case (VSS.Wheels, Wheels.WHEELS_SPORT_STEALTH):
            return "Sport Stealth"
        case (VSS.Wheels, Wheels.WHEELS_BLADE_GRAPHITE):
            return "Blade Graphite"
        case (VSS.Wheels, Wheels.WHEELS_LITE_STEALTH):
            return "Lite Stealth"
        case (VSS.Wheels, Wheels.WHEELS_SPORT_LUSTER):
            return "Sport Luster"
        case (VSS.Wheels, Wheels.WHEELS_SAPPHIRE_PACKAGE):
            return "Sapphire Package"
        case (VSS.Wheels, Wheels.WHEELS_RANGE_STEALTH):
            return "Range Stealth"

        case (VSS.PowerState, PowerState.POWER_STATE_SLEEP):
            return "Sleep"
        case (VSS.PowerState, PowerState.POWER_STATE_WINK):
            return "Wink"
        case (VSS.PowerState, PowerState.POWER_STATE_ACCESSORY):
            return "Accessory"
        case (VSS.PowerState, PowerState.POWER_STATE_DRIVE):
            return "Drive"
        case (VSS.PowerState, PowerState.POWER_STATE_LIVE_CHARGE):
            return "Live/Charge"
        case (VSS.PowerState, PowerState.POWER_STATE_SLEEP_CHARGE):
            return "Sleep/Charge"
        case (VSS.PowerState, PowerState.POWER_STATE_LIVE_UPDATE):
            return "Live/Update"
        case (VSS.PowerState, PowerState.POWER_STATE_CLOUD_2):
            return "Cloud 2"
        case (VSS.PowerState, PowerState.POWER_STATE_MONITOR):
            return "Monitor"

        case (VSS.EnergyType, EnergyType.ENERGY_TYPE_AC):
            return "AC"
        case (VSS.EnergyType, EnergyType.ENERGY_TYPE_DC):
            return "DC"
        case (VSS.EnergyType, EnergyType.ENERGY_TYPE_V2V):
            return "V2V"

        case (VSS.DriveMode, DriveMode.DRIVE_MODE_COMFORT):
            return "Smooth"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_SWIFT):
            return "Swift"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_WINTER):
            return "Winter"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_VALET):
            return "Valet"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_SPORT_PLUS):
            return "Sprint"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_SERVICE):
            return "Service"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_LAUNCH):
            return "Launch"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_FACTORY):
            return "Factory"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_TRANSPORT):
            return "Transport"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_TOW):
            return "Tow"
        case (VSS.DriveMode, DriveMode.DRIVE_MODE_TEST_DRIVE):
            return "Test Drive"

        case (VSS.GearPosition, GearPosition.GEAR_PARK):
            return "Park"
        case (VSS.GearPosition, GearPosition.GEAR_REVERSE):
            return "Reverse"
        case (VSS.GearPosition, GearPosition.GEAR_NEUTRAL):
            return "Neutral"
        case (VSS.GearPosition, GearPosition.GEAR_DRIVE):
            return "Drive"

        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_IDLE,
        ):
            return "Idle"
        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_DOWNLOADING,
        ):
            return "Downloading"
        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_DOWNLOAD_PAUSED,
        ):
            return "Paused"
        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_DOWNLOAD_COMPLETE,
        ):
            return "Complete"
        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_DOWNLOAD_FAILED,
        ):
            return "Failed"
        case (
            VSS.TcuDownloadStatus,
            TcuDownloadStatus.TCU_SOFTWARE_DOWNLOAD_STATUS_DOWNLOAD_CANCELED,
        ):
            return "Canceled"

        case _:
            if value in enum_type.values():
                return enum_type.Name(value)
            else:
                return f"{enum_type.DESCRIPTOR.name} {value}"


class LucidAPIInterceptor(grpc.aio.UnaryUnaryClientInterceptor):
    """RPC interceptor adding token-based authentication."""

    # RPC call credentials (includes session token)
    _credentials: Optional[grpc.CallCredentials] = None

    def set_credentials(self, credentials: Optional[grpc.CallCredentials]) -> None:
        """Set (or clear) the gRPC credentials used for this channel."""
        self._credentials = credentials

    async def intercept_unary_unary(
        self,
        continuation: Callable[[ClientCallDetails, None], UnaryUnaryCall],
        client_call_details: ClientCallDetails,
        request: None,
    ) -> UnaryUnaryCall | None:
        """Intercept a unary-unary invocation asynchronously."""

        client_call_details = ClientCallDetails(
            client_call_details.method,
            client_call_details.timeout,
            client_call_details.metadata,
            self._credentials,
            client_call_details.wait_for_ready,
        )

        response = await continuation(client_call_details, request)

        return response


def is_rate_limit_error(exception: BaseException) -> bool:
    """Return True if the exception is a rate-limiting error.

    Matches both the raw gRPC error and the APIError that
    _check_for_api_error converts it into. Methods call that converter inside
    their own body, so by the time a retry decorator sees the exception it is
    already an APIError -- matching only RpcError meant the retry never fired.
    """
    if isinstance(exception, APIError):
        return exception.code == StatusCode.RESOURCE_EXHAUSTED
    return (
        isinstance(exception, RpcError)
        and exception.code() == StatusCode.RESOURCE_EXHAUSTED
    )


class LucidAPI:
    """A wrapper around the API used by the Lucid mobile apps"""

    # API RPC channel
    _channel: grpc.aio.Channel

    # Expiration time of our current authentication token, or None if we do not
    # have a valid one yet (call .login()).
    _token_expiry_time: Optional[datetime]

    # Refresh token for our session
    _refresh_token: Optional[str]

    # Gigya JWT token used for some other authentication?
    _gigya_jwt: Optional[str]

    # User profile data from most recent login request, or None if not logged
    # in yet.
    _user_profile: Optional[UserProfile]

    # List of user vehicles
    _vehicles: list[Vehicle]

    # RPC call interceptor
    _interceptor: LucidAPIInterceptor

    # Service stubs generated from the gRPC Service definitions
    _login_service: login_session_pb2_grpc.LoginSessionStub
    _user_profile_service: user_profile_service_pb2_grpc.UserProfileServiceStub
    _trip_service: trip_service_pb2_grpc.TripServiceStub
    _vehicle_service: vehicle_state_service_pb2_grpc.VehicleStateServiceStub
    _charging_service: charging_service_pb2_grpc.ChargingServiceStub
    _salesforce_service: salesforce_service_pb2_grpc.SalesforceServiceStub
    _sentry_service: sentry_service_pb2_grpc.SentryServiceStub

    # Automatically wake sleeping vehicle along with commands?
    _auto_wake: bool

    def __init__(self, auto_wake: bool = False, region: Region = Region.US) -> None:
        """Initialize the API client

        :param auto_wake: Automatically send a wake request with commands that
        require it if the vehicle is sleeping.
        """

        # We start with a channel secured with "SSL credentials," i.e. normal
        # SSL/TLS certificate verification. Once we log in we can upgrade to
        # "token" credentials to keep an authenticated session.
        ssl_creds = grpc.ssl_channel_credentials()
        self._interceptor = LucidAPIInterceptor()
        # Typing ignored due to "_PartialStubMustCastOrIgnore" insanity in
        # grpc-stubs package.
        self._channel = grpc.aio.secure_channel(
            MOBILE_API_REGIONS[region],
            credentials=ssl_creds,
            interceptors=[self._interceptor],  # type: ignore
        )
        self._login_service = login_session_pb2_grpc.LoginSessionStub(self._channel)
        self._user_profile_service = (
            user_profile_service_pb2_grpc.UserProfileServiceStub(self._channel)
        )
        self._trip_service = trip_service_pb2_grpc.TripServiceStub(self._channel)
        self._vehicle_service = vehicle_state_service_pb2_grpc.VehicleStateServiceStub(
            self._channel
        )
        self._charging_service = charging_service_pb2_grpc.ChargingServiceStub(
            self._channel
        )
        self._salesforce_service = salesforce_service_pb2_grpc.SalesforceServiceStub(
            self._channel
        )
        self._sentry_service = sentry_service_pb2_grpc.SentryServiceStub(self._channel)
        self._refresh_token = None
        self._gigya_jwt = None
        self._token_expiry_time = None
        self._user_profile = None
        self._vehicles = []
        self._auto_wake = auto_wake

    async def __aenter__(self) -> "LucidAPI":
        await self._channel.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._channel.__aexit__(*exc)

    def _save_session(self, sess: login_session_pb2.SessionInfo) -> None:
        self._token_expiry_time = datetime.fromtimestamp(
            sess.expiry_time_sec, timezone.utc
        )
        self._refresh_token = sess.refresh_token
        self._gigya_jwt = sess.gigya_jwt

        _LOGGER.debug(
            "API authentication succeeded. Token expires at %s (%s from now)",
            self._token_expiry_time,
            self._token_expiry_time - datetime.now(timezone.utc),
        )

        creds = grpc.access_token_call_credentials(sess.id_token)
        self._interceptor.set_credentials(creds)

    @property
    def session_time_remaining(self) -> timedelta:
        """Time remaining before our session would expire without renewal.

        Returns timedelta(0) if not logged in yet.
        """
        if self._token_expiry_time is None:
            return timedelta(0)
        now = datetime.now(timezone.utc)
        if self._token_expiry_time > now:
            return self._token_expiry_time - now
        return timedelta(0)

    async def login(self, username: str, password: str) -> None:
        """Authenticate to the API using your Lucid account credentials"""

        # Lucid wants some sort of unique device ID. UUID provides a
        # cross-platform way of getting a relatively unique device ID.
        device_id = f'{uuid.getnode():x}'

        # The API responds with helpful schema validation messages if these
        # fields are wrong. If the API requirements change in the future, try
        # just looking at the message it returns to see if it says something
        # like "missing required field XYZ," or "invalid value for enumerator
        # type XYZ."
        request = login_session_pb2.LoginRequest(
            username=username,
            password=password,
            notification_channel_type=NotificationChannelType.NOTIFICATION_CHANNEL_FIREBASE,
            notification_device_token=device_id,
            os=login_session_pb2.Os.OS_IOS,
            locale='en_US',
            client_name=f'python-lucidmotors/{__version__}',
            device_id=device_id,
        )

        # The login endpoint gives us a bearer token we can use in future
        # requests. It comes with an expiration time, but there is a renewal
        # endpoint to keep the session alive. We don't need to log in again
        # unless we miss a renewal window.
        reply = await _check_for_api_error(self._login_service.Login(request))

        self._save_session(reply.session_info)

        self._user_profile = reply.user_profile
        self._vehicles = reply.user_vehicle_data

    async def login_with_refresh_token(self, refresh_token: str) -> None:
        """Authenticate using a refresh token from a previous login.

        Lets a long-running application persist a session across restarts
        without storing the account password. Lucid permits one account per
        car and the mobile app has no secondary logins, so a stored password
        is the primary account credential; a refresh token can be revoked
        with "log out all devices" instead of a password change.

        Note that unlike :meth:`login`, the token exchange returns only
        session info -- no user profile and no vehicle data -- so
        :attr:`user` stays ``None`` until you call :meth:`fetch_vehicles`
        or log in with credentials.

        :param refresh_token: a token previously obtained from
            :attr:`refresh_token` after a successful login.
        :raises APIError: if the token has been revoked or is invalid.
        """
        self._refresh_token = refresh_token
        await self.authentication_refresh()

    async def set_profile_photo(self, photo_bytes: bytes) -> Optional[str]:
        """Set the logged-in user's profile photo.

        Returns the uploaded photo URL on success."""

        request = user_profile_service_pb2.UploadUserProfilePhotoRequest(
            photo_bytes=b64encode(photo_bytes).decode('utf-8'),
        )

        reply = await _check_for_api_error(
            self._user_profile_service.UploadUserProfilePhoto(request)
        )

        return reply.photo_url

    async def get_referral_history(self) -> ReferralData:
        """Fetch the logged-in user's referral history."""

        if self._gigya_jwt is None:
            raise APIValueError('API did not provide a Gigya JWT token')
        if self._user_profile is None:
            raise APIValueError('User profile is missing')

        request = salesforce_service_pb2.ReferralHistoryRequest(
            email=self._user_profile.email,
        )

        reply = await _check_for_api_error(
            self._salesforce_service.ReferralHistory(
                request,
                metadata=[('gigyajwt', self._gigya_jwt)],
            )
        )

        if reply.statusCode != 200:
            raise APIValueError(f'Fetching referral history failed: {reply.message}')

        return reply.data

    @retry(
        retry=retry_if_exception(is_rate_limit_error),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=2, min=2, max=30),
    )
    async def authentication_refresh(self) -> None:
        """Get a fresh new token by using the refresh token.

        GetNewJWTToken is rate-limited server-side (RESOURCE_EXHAUSTED). Back
        off the same way fetch_vehicles does rather than surfacing the first
        throttle to the caller; a client that re-mints on failure otherwise
        turns one throttle into a burst.
        """
        request = login_session_pb2.GetNewJWTTokenRequest(
            refresh_token=self._refresh_token
        )
        reply = await _check_for_api_error(self._login_service.GetNewJWTToken(request))

        self._save_session(reply.session_info)
        assert self._token_expiry_time is not None  # always set by _save_session

        _LOGGER.debug(
            "Session refresh succeeded. New token expires at %s (%s from now)",
            self._token_expiry_time,
            self._token_expiry_time - datetime.now(timezone.utc),
        )

    async def close(self) -> None:
        """
        Close the underlying channel. Must be called to free resources if
        this object is not used as a context manager.
        """
        await self._channel.close(None)

    @property
    def refresh_token(self) -> Optional[str]:
        """Return the current refresh token, if authenticated.

        Persist this to re-authenticate later with
        :meth:`login_with_refresh_token` instead of storing the account
        password. Treat it as a secret: it is a long-lived bearer credential
        and does not appear to rotate on use.
        """
        return self._refresh_token

    @property
    def user(self) -> Optional[UserProfile]:
        """Return the logged-in user's profile information"""
        return self._user_profile

    @property
    def vehicles(self) -> list[Vehicle]:
        """
        Return a cached list of the logged-in user's Vehicles.
        Note: To get fresh vehicle information, call .fetch_vehicles()
        """
        return self._vehicles

    @alru_cache(maxsize=5, ttl=15)
    @retry(
        retry=retry_if_exception(is_rate_limit_error),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=2, min=2, max=30),
    )
    async def fetch_vehicles(self) -> list[Vehicle]:
        """
        Refresh the list (and status) of vehicles from the API.
        """

        request = login_session_pb2.GetUserVehiclesRequest()
        reply = await _check_for_api_error(self._login_service.GetUserVehicles(request))
        self._vehicles = reply.user_vehicle_data

        return self._vehicles

    def vehicle_is_awake(self, vehicle: Vehicle) -> bool:
        """
        Returns `True` if `vehicle` was awake (i.e. responding to commands) as
        of the last status update.
        """

        # There are a lot of power states. Do any others mean it's not listening?
        return vehicle.state.power != PowerState.POWER_STATE_SLEEP

    async def wakeup_vehicle(self, vehicle: Vehicle) -> None:
        """
        Wake up a specific vehicle.
        """

        request = vehicle_state_service_pb2.WakeupVehicleRequest(
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.WakeupVehicle(request))

    async def honk_horn(self, vehicle: Vehicle) -> None:
        """
        Honk the horn of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.HonkHornRequest(
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.HonkHorn(request))

    async def ride_height_control(
        self, vehicle: Vehicle, target_height: RideHeightStatus
    ) -> None:
        """
        Set the ride height of a Gravity. The vehicle rejects the call unless the phone is nearby.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.RideHeightControlRequest(
            target_height=target_height,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.RideHeightControl(request))

    async def lights_control(self, vehicle: Vehicle, action: LightAction) -> None:
        """
        Control the lights of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.LightsControlRequest(
            vehicle_id=vehicle.vehicle_id,
            action=action,
        )
        await _check_for_api_error(self._vehicle_service.LightsControl(request))

    async def lights_on(self, vehicle: Vehicle) -> None:
        """
        Turn on the lights of a specific vehicle.
        """

        await self.lights_control(vehicle, LightAction.LIGHT_ACTION_ON)

    async def lights_off(self, vehicle: Vehicle) -> None:
        """
        Turn off the lights of a specific vehicle.
        """

        await self.lights_control(vehicle, LightAction.LIGHT_ACTION_OFF)

    async def lights_flash(self, vehicle: Vehicle) -> None:
        """
        Flash the lights of a specific vehicle.
        """

        await self.lights_control(vehicle, LightAction.LIGHT_ACTION_FLASH)

    async def charge_port_control(self, vehicle: Vehicle, state: DoorState) -> None:
        """
        Control the charge port door of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.ControlChargePortRequest(
            closure_state=state,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.ControlChargePort(request))

    async def charge_port_open(self, vehicle: Vehicle) -> None:
        """
        Open the charge port door of a specific vehicle.
        """

        await self.charge_port_control(vehicle, DoorState.DOOR_STATE_OPEN)

    async def charge_port_close(self, vehicle: Vehicle) -> None:
        """
        Close the charge port door of a specific vehicle.
        """

        await self.charge_port_control(vehicle, DoorState.DOOR_STATE_CLOSED)

    async def door_locks_control(
        self, vehicle: Vehicle, state: LockState, doors: list[int] = list(range(1, 5))
    ) -> None:
        """
        Control the doors of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.DoorLocksControlRequest(
            door_location=doors,
            lock_state=state,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.DoorLocksControl(request))

    async def doors_unlock(
        self, vehicle: Vehicle, doors: list[int] = list(range(1, 5))
    ) -> None:
        """
        Open the doors of a specific vehicle.
        """

        await self.door_locks_control(vehicle, LockState.LOCK_STATE_UNLOCKED, doors)

    async def doors_lock(
        self, vehicle: Vehicle, doors: list[int] = list(range(1, 5))
    ) -> None:
        """
        Close the doors of a specific vehicle.
        """

        await self.door_locks_control(vehicle, LockState.LOCK_STATE_LOCKED, doors)

    async def frunk_control(self, vehicle: Vehicle, state: DoorState) -> None:
        """
        Control the frunk door of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.FrontCargoControlRequest(
            closure_state=state,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.FrontCargoControl(request))

    async def frunk_open(self, vehicle: Vehicle) -> None:
        """
        Open the frunk door of a specific vehicle.
        """

        await self.frunk_control(vehicle, DoorState.DOOR_STATE_OPEN)

    async def frunk_close(self, vehicle: Vehicle) -> None:
        """
        Close the frunk door of a specific vehicle.
        """

        await self.frunk_control(vehicle, DoorState.DOOR_STATE_CLOSED)

    async def trunk_control(self, vehicle: Vehicle, state: DoorState) -> None:
        """
        Control the trunk door of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.RearCargoControlRequest(
            closure_state=state,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.RearCargoControl(request))

    async def trunk_open(self, vehicle: Vehicle) -> None:
        """
        Open the trunk door of a specific vehicle.
        """

        await self.trunk_control(vehicle, DoorState.DOOR_STATE_OPEN)

    async def trunk_close(self, vehicle: Vehicle) -> None:
        """
        Close the trunk door of a specific vehicle.
        """

        await self.trunk_control(vehicle, DoorState.DOOR_STATE_CLOSED)

    async def defrost_control(self, vehicle: Vehicle, action: DefrostState) -> None:
        """
        Control the defrost mode of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.HvacDefrostControlRequest(
            hvac_defrost=action,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.HvacDefrostControl(request))

    async def defrost_on(self, vehicle: Vehicle) -> None:
        """
        Turn on the defrost mode of a specific vehicle.
        """

        await self.defrost_control(vehicle, DefrostState.DEFROST_ON)

    async def defrost_off(self, vehicle: Vehicle) -> None:
        """
        Turn off the defrost mode of a specific vehicle.
        """

        await self.defrost_control(vehicle, DefrostState.DEFROST_OFF)

    async def set_cabin_temperature(
        self, vehicle: Vehicle, temperature: Optional[float]
    ) -> None:
        """
        Set cabin temperature (in celcius) for preconditioning.
        Disables preconditioning if temperature is None.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        if temperature is None:
            power = HvacPower.HVAC_OFF
            temperature = 0.0
        else:
            power = HvacPower.HVAC_PRECONDITION

        request = vehicle_state_service_pb2.SetCabinTemperatureRequest(
            temperature=temperature,
            state=power,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SetCabinTemperature(request))

    async def battery_precon_control(
        self, vehicle: Vehicle, action: BatteryPreconStatus
    ) -> None:
        """
        Control battery preconditioning for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SetBatteryPreconRequest(
            vehicle_id=vehicle.vehicle_id,
            status=action,
        )
        await _check_for_api_error(self._vehicle_service.SetBatteryPrecon(request))

    async def battery_precon_on(self, vehicle: Vehicle) -> None:
        """
        Turn on battery preconditioning for a specific vehicle.
        """

        await self.battery_precon_control(
            vehicle, BatteryPreconStatus.BATTERY_PRECON_ON
        )

    async def battery_precon_off(self, vehicle: Vehicle) -> None:
        """
        Turn off battery preconditioning for a specific vehicle.
        """

        await self.battery_precon_control(
            vehicle, BatteryPreconStatus.BATTERY_PRECON_OFF
        )

    async def get_update_release_notes(
        self, version: str, vehicle: Optional[Vehicle] = None
    ) -> GetDocumentInfoResponse:
        """
        Fetch release notes and description given a software version, e.g.
        '2.1.47'.

        The API rejects the request with PERMISSION_DENIED unless it names a
        vehicle, so pass `vehicle`. It is optional only to keep the existing
        signature valid.
        """

        request = vehicle_state_service_pb2.GetDocumentInfoRequest(
            vehicle_id=vehicle.vehicle_id if vehicle is not None else '',
            version=version,
            document_type=DocumentType.DOCUMENT_TYPE_RELEASE_NOTES_POST,
        )

        return await _check_for_api_error(
            self._vehicle_service.GetDocumentInfo(request)
        )

    async def get_owners_manual(
        self, version: str, vehicle: Optional[Vehicle] = None
    ) -> str:
        """
        Fetch owner's manual URL given a software version, e.g. '2.1.47'.

        Like get_update_release_notes(), the API requires `vehicle`.
        """

        request = vehicle_state_service_pb2.GetDocumentInfoRequest(
            vehicle_id=vehicle.vehicle_id if vehicle is not None else '',
            version=version,
            document_type=DocumentType.DOCUMENT_TYPE_OWNERS_MANUAL,
        )

        result = await _check_for_api_error(
            self._vehicle_service.GetDocumentInfo(request)
        )
        return result.url

    async def get_document_info(
        self, vehicle: Vehicle, document_type: DocumentType, version: str = ''
    ) -> GetDocumentInfoResponse:
        """
        Fetch the URL and description of a document of any type for a specific
        vehicle. `version` is the software version the document is for, where
        the type depends on one.
        """

        request = vehicle_state_service_pb2.GetDocumentInfoRequest(
            vehicle_id=vehicle.vehicle_id,
            version=version,
            document_type=document_type,
        )

        return await _check_for_api_error(
            self._vehicle_service.GetDocumentInfo(request)
        )

    async def get_service_notice(self, vehicle: Vehicle) -> GetDocumentInfoResponse:
        """
        Fetch the service notice for a specific vehicle.

        Gravity has its own document types, so this asks for
        DOCUMENT_TYPE_GTY_SERVICE_NOTICE on a Gravity and
        DOCUMENT_TYPE_SERVICE_NOTICE otherwise. Passes the car's installed
        software version.
        """

        if vehicle.config.model == Model.MODEL_GRAVITY:
            document_type = DocumentType.DOCUMENT_TYPE_GTY_SERVICE_NOTICE
        else:
            document_type = DocumentType.DOCUMENT_TYPE_SERVICE_NOTICE

        return await self.get_document_info(
            vehicle, document_type, vehicle.state.chassis.software_version
        )

    async def get_recall_notice(self, vehicle: Vehicle) -> GetDocumentInfoResponse:
        """
        Fetch the recall notice for a specific vehicle.

        Gravity has its own document types, so this asks for
        DOCUMENT_TYPE_GTY_RECALL_NOTICE on a Gravity and
        DOCUMENT_TYPE_RECALL_NOTICE otherwise. Passes the car's installed
        software version.
        """

        if vehicle.config.model == Model.MODEL_GRAVITY:
            document_type = DocumentType.DOCUMENT_TYPE_GTY_RECALL_NOTICE
        else:
            document_type = DocumentType.DOCUMENT_TYPE_RECALL_NOTICE

        return await self.get_document_info(
            vehicle, document_type, vehicle.state.chassis.software_version
        )

    async def apply_update(self, vehicle: Vehicle) -> None:
        """
        Apply an available software update. Target version cannot be chosen, it
        will always be the latest update available to the car.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.ApplySoftwareUpdateRequest(
            vehicle_id=vehicle.vehicle_id,
        )

        await _check_for_api_error(self._vehicle_service.ApplySoftwareUpdate(request))

    async def ota_version_history(
        self, vehicle: Vehicle, limit: int = 100
    ) -> list[OtaVersion]:
        """
        Fetch the software versions a vehicle has had installed, oldest first.

        This reads Lucid's records, not the car, so it does not wake it. The
        API also returns a build name for each entry; it embeds other
        vehicles' VINs, so it is deliberately dropped here. Entries without a
        version or a readable time are skipped.

        :param vehicle: The vehicle to fetch the history for
        :param limit: Maximum number of entries to ask for
        """

        request = vehicle_state_service_pb2.GetOtaVersionHistoryRequest(
            vin=vehicle.config.vin,
            offset=0,
            limit=limit,
        )
        reply = await _check_for_api_error(
            self._vehicle_service.GetOtaVersionHistory(request)
        )

        history = []
        for value in reply.values:
            try:
                when = datetime.fromisoformat(value.updateTime)
            except ValueError:
                continue
            if not value.version:
                continue
            # The API sends naive timestamps; they are UTC.
            when = (
                when.replace(tzinfo=timezone.utc)
                if when.tzinfo is None
                else when.astimezone(timezone.utc)
            )
            history.append(OtaVersion(version=value.version, update_time=when))

        history.sort(key=lambda entry: entry.update_time)
        return history

    async def keyless_driving_control(
        self, vehicle: Vehicle, state: KeylessDrivingState
    ) -> None:
        """
        Allow or disallow driving without a key present for a specific
        vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.KeylessDrivingActionRequest(
            vehicle_id=vehicle.vehicle_id,
            action=state,
        )
        await _check_for_api_error(self._vehicle_service.KeylessDrivingAction(request))

    async def keyless_driving_on(self, vehicle: Vehicle) -> None:
        """
        Allow driving without a key present for a specific vehicle.
        """

        await self.keyless_driving_control(
            vehicle, KeylessDrivingState.KEYLESS_DRIVING_ON
        )

    async def keyless_driving_off(self, vehicle: Vehicle) -> None:
        """
        Require a key to drive for a specific vehicle.
        """

        await self.keyless_driving_control(
            vehicle, KeylessDrivingState.KEYLESS_DRIVING_OFF
        )

    async def set_charge_limit(self, vehicle: Vehicle, value: int) -> None:
        """
        Set the charge limit for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SetChargeLimitRequest(
            limit_percent=value,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SetChargeLimit(request))

    async def get_charging_schedule(self, vehicle: Vehicle) -> ChargingSchedule:
        """
        Get the scheduled-charging settings of a specific vehicle.

        The schedule is not part of the vehicle list; it comes from its own
        request. Times are strings as the car's app sends them; the format is
        not documented, so read one back before building one to set.

        :param vehicle: The vehicle to read the schedule of
        :return: The schedule: `schedule_on`, `start_time`, `end_time`,
                 `weekday_on` and `charging_available`
        """

        request = vehicle_state_service_pb2.GetVehicleStateRequest(
            vehicle_id=vehicle.vehicle_id,
        )
        reply = await _check_for_api_error(
            self._vehicle_service.GetVehicleState(request)
        )
        return reply.charging_schedule

    async def set_charging_schedule(
        self,
        vehicle: Vehicle,
        schedule_on: bool,
        start_time: str,
        end_time: str,
        weekday_on: bool = False,
    ) -> None:
        """
        Set the scheduled-charging settings of a specific vehicle.

        :param vehicle: The vehicle to set the schedule for
        :param schedule_on: Whether scheduled charging is enabled
        :param start_time: When charging may start, in the format
                           `get_charging_schedule` returns
        :param end_time: When charging should end, in the same format
        :param weekday_on: The proto's `weekday_on` flag; false when unsure
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.UpdateChargingScheduleRequest(
            schedule_on=schedule_on,
            start_time=start_time,
            end_time=end_time,
            weekday_on=weekday_on,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(
            self._vehicle_service.UpdateChargingSchedule(request)
        )

    async def get_charging_data_records(
        self, ema_id: str, offset: int = 0, limit: int = 50
    ) -> list[ChargingDataRecord]:
        """
        Get the charge detail records Lucid holds for a charging account.

        :param ema_id: The account's `ema_id`, from the vehicle's config
        :param offset: How many records to skip
        :param limit: The most records to return
        :return: The records: id, start and stop time, energy, parking time,
                 location and currency
        """

        request = charging_service_pb2.GetCdrsRequest(
            ema_id=ema_id, offset=offset, limit=limit
        )
        reply = await _check_for_api_error(self._charging_service.GetCdrs(request))
        return list(reply.cdr)

    async def charging_control(self, vehicle: Vehicle, action: ChargeAction) -> None:
        """
        Enable or disable charging for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.ChargeControlRequest(
            action=action,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.ChargeControl(request))

    async def start_charging(self, vehicle: Vehicle) -> None:
        """
        Start charging a specific vehicle.
        """

        await self.charging_control(vehicle, ChargeAction.CHARGE_ACTION_START)

    async def stop_charging(self, vehicle: Vehicle) -> None:
        """
        Stop charging a specific vehicle.
        """

        await self.charging_control(vehicle, ChargeAction.CHARGE_ACTION_STOP)

    async def sentry_mode_control(
        self, vehicle: Vehicle, state: SentryModeState
    ) -> None:
        """
        Enable or disable sentry mode for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = sentry_service_pb2.SetSentryModeRequest(
            vehicle_id=vehicle.vehicle_id,
            state=state,
        )
        await _check_for_api_error(self._sentry_service.SetSentryMode(request))

    async def sentry_mode_on(self, vehicle: Vehicle) -> None:
        """
        Enable sentry mode for a specific vehicle.
        """

        await self.sentry_mode_control(vehicle, SentryModeState.SENTRY_MODE_ENABLED)

    async def sentry_mode_off(self, vehicle: Vehicle) -> None:
        """
        Disable sentry mode for a specific vehicle.
        """

        await self.sentry_mode_control(vehicle, SentryModeState.SENTRY_MODE_DISABLED)

    async def enhanced_deterrence_control(
        self, vehicle: Vehicle, state: SentryModeState
    ) -> None:
        """
        Enable or disable enhanced deterrence for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = sentry_service_pb2.SetEnhancedDeterrenceRequest(
            vehicle_id=vehicle.vehicle_id,
            state=state,
        )
        await _check_for_api_error(self._sentry_service.SetEnhancedDeterrence(request))

    async def enhanced_deterrence_on(self, vehicle: Vehicle) -> None:
        """
        Enable enhanced deterrence for a specific vehicle.
        """

        await self.enhanced_deterrence_control(
            vehicle, SentryModeState.SENTRY_MODE_ENABLED
        )

    async def enhanced_deterrence_off(self, vehicle: Vehicle) -> None:
        """
        Disable enhanced deterrence for a specific vehicle.
        """

        await self.enhanced_deterrence_control(
            vehicle, SentryModeState.SENTRY_MODE_DISABLED
        )

    async def sentry_mode_at_home_control(
        self, vehicle: Vehicle, state: SentryModeState
    ) -> None:
        """
        Enable or disable sentry mode at home for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = sentry_service_pb2.SetSentryModeAtHomeRequest(
            vehicle_id=vehicle.vehicle_id,
            state=state,
        )
        await _check_for_api_error(self._sentry_service.SetSentryModeAtHome(request))

    async def sentry_mode_at_home_on(self, vehicle: Vehicle) -> None:
        """
        Enable sentry mode at home for a specific vehicle.
        """

        await self.sentry_mode_at_home_control(
            vehicle, SentryModeState.SENTRY_MODE_ENABLED
        )

    async def sentry_mode_at_home_off(self, vehicle: Vehicle) -> None:
        """
        Disable sentry mode at home for a specific vehicle.
        """

        await self.sentry_mode_at_home_control(
            vehicle, SentryModeState.SENTRY_MODE_DISABLED
        )

    async def sentry_mode_at_work_control(
        self, vehicle: Vehicle, state: SentryModeState
    ) -> None:
        """
        Enable or disable sentry mode at work for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = sentry_service_pb2.SetSentryModeAtWorkRequest(
            vehicle_id=vehicle.vehicle_id,
            state=state,
        )
        await _check_for_api_error(self._sentry_service.SetSentryModeAtWork(request))

    async def sentry_mode_at_work_on(self, vehicle: Vehicle) -> None:
        """
        Enable sentry mode at work for a specific vehicle.
        """

        await self.sentry_mode_at_work_control(
            vehicle, SentryModeState.SENTRY_MODE_ENABLED
        )

    async def sentry_mode_at_work_off(self, vehicle: Vehicle) -> None:
        """
        Disable sentry mode at work for a specific vehicle.
        """

        await self.sentry_mode_at_work_control(
            vehicle, SentryModeState.SENTRY_MODE_DISABLED
        )

    async def turn_off_sentry_alarm(self, vehicle: Vehicle) -> None:
        """
        Turn off the sentry alarm for a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = sentry_service_pb2.TurnOffSentryAlarmRequest(
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._sentry_service.TurnOffSentryAlarm(request))

    async def get_sentry_event(self, event_id: str) -> GetEventResponse:
        """
        Get a specific sentry event for a specific vehicle.
        """

        request = sentry_service_pb2.GetEventRequest(
            event_id=event_id,
        )
        return await _check_for_api_error(self._sentry_service.GetEvent(request))

    async def get_sentry_events(
        self,
        vehicle_id: str,
        start_time_utc: datetime,
        end_time_utc: datetime,
        offset: int = 0,
        limit: int = 100,
    ) -> GetEventsResponse:
        """
        Get all sentry events for a specific vehicle.
        """

        start_time_utc_pb = Timestamp()
        end_time_utc_pb = Timestamp()

        start_time_utc_pb.FromDatetime(start_time_utc)
        end_time_utc_pb.FromDatetime(end_time_utc)

        request = sentry_service_pb2.GetEventsRequest(
            vehicle_id=vehicle_id,
            offset=offset,
            limit=limit,
            start_time_utc=start_time_utc_pb,
            end_time_utc=end_time_utc_pb,
        )
        return await _check_for_api_error(self._sentry_service.GetEvents(request))

    async def alarm_control(self, vehicle: Vehicle, mode: AlarmMode) -> None:
        """
        Control the alarm of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SecurityAlarmControlRequest(
            mode=mode,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SecurityAlarmControl(request))

    async def all_windows_control(
        self, vehicle: Vehicle, action: WindowSwitchState
    ) -> None:
        """
        Control all of the windows of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.AllWindowControlRequest(
            state=action,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.AllWindowControl(request))

    async def close_all_windows(self, vehicle: Vehicle) -> None:
        """
        Close all of the windows of a specific vehicle.
        """

        await self.all_windows_control(
            vehicle, WindowSwitchState.WINDOW_SWITCH_STATE_AUTO_UP_ALL
        )

    async def open_all_windows(self, vehicle: Vehicle) -> None:
        """
        Open all of the windows of a specific vehicle slightly.
        Repeated calls roll down the windows further.
        """

        await self.all_windows_control(
            vehicle, WindowSwitchState.WINDOW_SWITCH_STATE_VENT_ALL
        )

    async def seat_climate_control(
        self, vehicle: Vehicle, **kwargs: SeatClimateMode
    ) -> None:
        """
        Control individual seat heating or venting of a specific vehicle.

        Possible zones to change are:

            - driver_heat_backrest_zone1
            - driver_heat_backrest_zone3
            - driver_heat_cushion_zone2
            - driver_heat_cushion_zone4
            - driver_vent_backrest
            - driver_vent_cushion
            - front_passenger_heat_backrest_zone1
            - front_passenger_heat_backrest_zone3
            - front_passenger_heat_cushion_zone2
            - front_passenger_heat_cushion_zone4
            - front_passenger_vent_backrest
            - front_passenger_vent_cushion
            - rear_passenger_heat_left
            - rear_passenger_heat_center
            - rear_passenger_heat_right

        Omitted zones will be unchanged.

        At least in the Air, the pairs of e.g. "zone2" and "zone4" are bound
        together and cannot be changed individually. Maybe those are for future
        vehicles.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SeatClimateControlRequest(
            vehicle_id=vehicle.vehicle_id, **kwargs
        )
        await _check_for_api_error(self._vehicle_service.SeatClimateControl(request))

    async def max_ac_control(self, vehicle: Vehicle, action: MaxACState) -> None:
        """
        Control the Max A/C setting of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SetMaxACRequest(
            state=action,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SetMaxAC(request))

    async def max_ac_on(self, vehicle: Vehicle) -> None:
        """
        Turn on the Max A/C setting of a specific vehicle.
        """

        await self.max_ac_control(vehicle, MaxACState.MAX_AC_STATE_ON)

    async def max_ac_off(self, vehicle: Vehicle) -> None:
        """
        Turn off the Max A/C setting of a specific vehicle.
        """

        await self.max_ac_control(vehicle, MaxACState.MAX_AC_STATE_OFF)

    async def steering_wheel_heater_control(
        self, vehicle: Vehicle, level: SteeringWheelHeaterLevel
    ) -> None:
        """
        Control the steering wheel heater of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SteeringWheelHeaterRequest(
            level=level,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SteeringWheelHeater(request))

    async def creature_comfort_control(
        self, vehicle: Vehicle, mode: CreatureComfortMode
    ) -> None:
        """
        Control the creature comfort mode of a specific vehicle.
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SetCreatureComfortModeRequest(
            mode=mode,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(
            self._vehicle_service.SetCreatureComfortMode(request)
        )

    async def set_ac_current_limit(self, vehicle: Vehicle, current_limit: int) -> None:
        """
        Set the AC current limit for a specific vehicle.

        :param vehicle: The vehicle to set the AC current limit for
        :param current_limit: The AC current limit in amperes (A)
        """

        if self._auto_wake and not self.vehicle_is_awake(vehicle):
            await self.wakeup_vehicle(vehicle)

        request = vehicle_state_service_pb2.SetACCurrLimitRequest(
            ac_curr_lim=current_limit,
            vehicle_id=vehicle.vehicle_id,
        )
        await _check_for_api_error(self._vehicle_service.SetACCurrLimit(request))

    async def get_ac_current_settings(self, vehicle: Vehicle) -> dict[str, int]:
        """
        Get the current AC current settings for a specific vehicle.

        :param vehicle: The vehicle to get AC current settings for
        :return: Dictionary containing AC current settings:
                - 'active_session_limit': Current AC current limit for active charging session (A)
                - 'energy_limit': Energy AC current limit (A)
                - 'requested_limit': Requested AC current limit (A)
        """

        # Get fresh vehicle state to ensure we have current AC current settings
        await self.fetch_vehicles()

        # Find the updated vehicle data
        updated_vehicle = next(
            (v for v in self._vehicles if v.vehicle_id == vehicle.vehicle_id), None
        )

        if not updated_vehicle:
            raise APIValueError(f"Vehicle {vehicle.vehicle_id} not found")

        return {
            'active_session_limit': getattr(
                updated_vehicle.state.charging, 'active_session_ac_current_limit', 0
            ),
            'energy_limit': getattr(
                updated_vehicle.state.charging, 'energy_ac_current_limit', 0
            ),
            'requested_limit': getattr(
                updated_vehicle.state.mobile_app_request, 'ac_current_limit_req', 0
            ),
        }
