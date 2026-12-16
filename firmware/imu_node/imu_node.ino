/*
 * IMU sensor node: MPU6050 -> CAN (message IMU, id 0x122, 100 Hz).
 *
 * REFERENCE CODE - written against the signal database in fsttelem/signals.yaml but NOT yet
 * tested on hardware. Check the wiring, the MCP2515 crystal (8 or 16 MHz) and the IMU mounting
 * axes before trusting any numbers.
 *
 * Hardware: ESP32 (or any Arduino), MCP2515 CAN module on SPI (CS = 5), MPU6050 on I2C.
 * Library:  "mcp_can" by coryjfowler.
 *
 * Frame layout (little-endian, see docs/SIGNALS.md):
 *   bytes 0-1  ax        int16, 0.001 g     (+ = forward)
 *   bytes 2-3  ay        int16, 0.001 g     (+ = left turn)
 *   bytes 4-5  az        int16, 0.001 g
 *   bytes 6-7  yaw_rate  int16, 0.01 deg/s  (+ = CCW)
 */
#include <Wire.h>
#include <SPI.h>
#include <mcp_can.h>

const uint8_t  CAN_CS      = 5;
const uint32_t CAN_ID_IMU  = 0x122;
const uint8_t  MPU_ADDR    = 0x68;
const uint32_t PERIOD_MS   = 10;          // 100 Hz

MCP_CAN CAN(CAN_CS);

static void mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  Wire.endTransmission();
}

static int16_t clamp16(float v) {
  if (v > 32767.f) return 32767;
  if (v < -32768.f) return -32768;
  return (int16_t)v;
}

void setup() {
  Serial.begin(115200);
  Wire.begin();
  mpuWrite(0x6B, 0x00);   // wake up
  mpuWrite(0x1C, 0x10);   // accel +-8 g  -> 4096 LSB/g
  mpuWrite(0x1B, 0x08);   // gyro +-500 dps -> 65.5 LSB/dps

  if (CAN.begin(MCP_ANY, CAN_500KBPS, MCP_8MHZ) != CAN_OK) {   // MCP_16MHZ for 16 MHz modules
    Serial.println("CAN init failed");
    while (true) delay(1000);
  }
  CAN.setMode(MCP_NORMAL);
}

void loop() {
  static uint32_t next = millis();
  if ((int32_t)(millis() - next) < 0) return;
  next += PERIOD_MS;

  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);
  Wire.endTransmission(false);
  Wire.requestFrom(MPU_ADDR, (uint8_t)14);
  int16_t raw[7];
  for (int i = 0; i < 7; i++) {
    uint8_t hi = Wire.read();                               // read order matters: high byte first,
    uint8_t lo = Wire.read();                               // so no two Wire.read() in one expression
    raw[i] = (int16_t)((hi << 8) | lo);                     // ax ay az temp gx gy gz
  }

  // Adjust the signs/axes here to match how the IMU is mounted on the car.
  int16_t ax  = clamp16(raw[0] * (1000.0f / 4096.0f));
  int16_t ay  = clamp16(raw[1] * (1000.0f / 4096.0f));
  int16_t az  = clamp16(raw[2] * (1000.0f / 4096.0f));
  int16_t yaw = clamp16(raw[6] * (100.0f / 65.5f));

  uint8_t buf[8];
  memcpy(buf + 0, &ax, 2);    // ESP32/AVR are little-endian, matching the DBC
  memcpy(buf + 2, &ay, 2);
  memcpy(buf + 4, &az, 2);
  memcpy(buf + 6, &yaw, 2);
  CAN.sendMsgBuf(CAN_ID_IMU, 0, 8, buf);
}
