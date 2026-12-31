
#include <NimBLEDevice.h>
#include <string.h>

// ==================================================
// ESP32 CAR CLUSTER
// Fuel + Battery + Speed + BLE Navigation
// Raspberry Pi communication through USB Serial
// NimBLE-Arduino 3.0.0-dev
// ==================================================

// ---------------- GPIO CONFIGURATION ----------------

const int FUEL_PIN  = 34;
const int BATT_PIN  = 35;
const int SPEED_PIN = 32;

// ---------------- SIMULATION LIMITS ----------------

const float BATT_MIN_V = 10.5;
const float BATT_MAX_V = 12.6;

const int SPEED_MAX_KMH = 120;

// ---------------- BLE UUIDs ----------------

static const char* SVC_DASH =
    "c0de0001-5a1e-4b1d-9c3a-1f2e3d4c5b6a";

static const char* CHR_FUEL =
    "c0de0002-5a1e-4b1d-9c3a-1f2e3d4c5b6a";

static const char* CHR_NAV =
    "c0de0003-5a1e-4b1d-9c3a-1f2e3d4c5b6a";

// ---------------- BLE VARIABLES ----------------

NimBLECharacteristic* fuelChar = nullptr;

int lastFuelPct = -1;

// ---------------- NAVIGATION BUFFER ----------------

portMUX_TYPE navMux = portMUX_INITIALIZER_UNLOCKED;

char navBuf[200] = {0};
volatile bool navReady = false;

// ---------------- ADC AVERAGING ----------------

int readAvg(int pin) {

    long sum = 0;

    for (int i = 0; i < 16; i++) {
        sum += analogRead(pin);
        delay(1);
    }

    return sum / 16;
}

// ---------------- NAVIGATION CALLBACK ----------------

class NavCallbacks : public NimBLECharacteristicCallbacks {

public:

    uint8_t onWrite(
        NimBLECharacteristic* c,
        NimBLEAttValue& value,
        NimBLEConnInfo& info
    ) override {

        size_t n = value.length();

        if (n >= sizeof(navBuf)) {
            n = sizeof(navBuf) - 1;
        }

        portENTER_CRITICAL(&navMux);

        memcpy(navBuf, value.data(), n);

        navBuf[n] = '\0';

        navReady = true;

        portEXIT_CRITICAL(&navMux);

        return NimBLEGattStatus::Success;
    }
};

// Callback object must remain alive
static NavCallbacks navCallbacks;

// ==================================================
// SETUP
// ==================================================

void setup() {

    // USB Serial
    Serial.begin(115200);

    // ADC configuration
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);

    // Initialize BLE
    NimBLEDevice::init("CarCluster");

    NimBLEDevice::setMTU(185);

    // Create BLE server
    NimBLEServer* server = NimBLEDevice::createServer();

    server->advertiseOnDisconnect(true);

    // Create dashboard service
    NimBLEService* dash =
        server->createService(SVC_DASH);

    // ---------------- FUEL CHARACTERISTIC ----------------

    fuelChar = dash->createCharacteristic(
        CHR_FUEL,
        NIMBLE_PROPERTY::READ |
        NIMBLE_PROPERTY::NOTIFY
    );

    // ---------------- NAVIGATION CHARACTERISTIC ----------------

    NimBLECharacteristic* nav =
        dash->createCharacteristic(
            CHR_NAV,
            NIMBLE_PROPERTY::WRITE |
            NIMBLE_PROPERTY::WRITE_NR
        );

    // Register callback
    nav->setCallbacks(navCallbacks);

    // Start BLE service
    dash->start();

    // ---------------- BLE ADVERTISING ----------------

    NimBLEAdvertising* adv =
        NimBLEDevice::getAdvertising();

    adv->addServiceUUID(SVC_DASH);

    adv->enableScanResponse(true);

    adv->start();
}

// ==================================================
// MAIN LOOP
// ==================================================

void loop() {

    // ---------------- READ SENSORS ----------------

    int fuelADC  = readAvg(FUEL_PIN);
    int battADC  = readAvg(BATT_PIN);
    int speedADC = readAvg(SPEED_PIN);

    // ---------------- FUEL CALCULATION ----------------

    int fuelPct = constrain(
        fuelADC * 100 / 4095,
        0,
        100
    );

    // ---------------- BATTERY CALCULATION ----------------

    float battVoltage =
        BATT_MIN_V +
        (battADC / 4095.0) *
        (BATT_MAX_V - BATT_MIN_V);

    int battPct = constrain(
        (int)(
            ((battVoltage - BATT_MIN_V) /
            (BATT_MAX_V - BATT_MIN_V)) * 100.0
        ),
        0,
        100
    );

    // ---------------- SPEED CALCULATION ----------------

    int speedKmh = constrain(
        speedADC * SPEED_MAX_KMH / 4095,
        0,
        SPEED_MAX_KMH
    );

    // ---------------- JSON SERIAL OUTPUT ----------------

    char line[200];

    snprintf(
        line,
        sizeof(line),

        "{\"fuel_adc\":%d,\"fuel_pct\":%d,"
        "\"batt_adc\":%d,\"batt_voltage\":%.2f,"
        "\"batt_pct\":%d,"
        "\"speed_adc\":%d,\"speed_kmh\":%d}",

        fuelADC,
        fuelPct,
        battADC,
        battVoltage,
        battPct,
        speedADC,
        speedKmh
    );

    Serial.println(line);

    // ---------------- FUEL BLE NOTIFICATION ----------------

    if (fuelPct != lastFuelPct) {

        uint8_t v = (uint8_t)fuelPct;

        fuelChar->setValue(&v, 1);

        fuelChar->notify();

        lastFuelPct = fuelPct;
    }

    // ---------------- NAVIGATION TO RASPBERRY PI ----------------

    char copy[200];

    bool hasNavigation = false;

    portENTER_CRITICAL(&navMux);

    if (navReady) {

        strcpy(copy, navBuf);

        navReady = false;

        hasNavigation = true;
    }

    portEXIT_CRITICAL(&navMux);

    if (hasNavigation) {

        Serial.print("N,");

        Serial.println(copy);
    }

    // ---------------- UPDATE INTERVAL ----------------

    delay(200);
}
