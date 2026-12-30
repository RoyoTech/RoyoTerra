import * as THREE from "three";

/**
 * Computes sun direction vector in Three.js world space (+X = East, +Y = Up, +Z = South)
 * from real latitude, longitude, local hour, and UTC offset (equinox-spring solar arc).
 */
export function computeSunDirection(
  latDeg: number,
  lonDeg: number,
  localHour: number,
  utcOffset: number,
  dayOfYear = 75
): { direction: THREE.Vector3; elevationDeg: number; azimuthDeg: number } {
  const latRad = THREE.MathUtils.degToRad(latDeg);
  const declRad = THREE.MathUtils.degToRad(23.44 * Math.sin(((2 * Math.PI) / 365) * (dayOfYear - 81)));
  const utcHour = localHour - utcOffset;
  const solarHour = utcHour + lonDeg / 15.0;
  const hourAngleRad = THREE.MathUtils.degToRad((solarHour - 12.0) * 15.0);

  const sinAlt =
    Math.sin(latRad) * Math.sin(declRad) +
    Math.cos(latRad) * Math.cos(declRad) * Math.cos(hourAngleRad);
  const altRad = Math.asin(THREE.MathUtils.clamp(sinAlt, -1, 1));

  const cosAlt = Math.max(1e-5, Math.cos(altRad));
  const sinAz = (-Math.cos(declRad) * Math.sin(hourAngleRad)) / cosAlt;
  const cosAz = (Math.sin(declRad) - Math.sin(latRad) * sinAlt) / (Math.cos(latRad) * cosAlt);
  const azRad = Math.atan2(sinAz, cosAz); // 0 = North, +PI/2 = East

  const east = Math.sin(azRad) * Math.cos(altRad);
  const north = Math.cos(azRad) * Math.cos(altRad);
  const up = Math.sin(altRad);

  const dir = new THREE.Vector3(east, up, -north).normalize();
  return {
    direction: dir,
    elevationDeg: THREE.MathUtils.radToDeg(altRad),
    azimuthDeg: (THREE.MathUtils.radToDeg(azRad) + 360) % 360,
  };
}
