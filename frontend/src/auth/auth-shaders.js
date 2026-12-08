/* Original artwork remains the material source; relighting is evaluated per pixel. */
(function (root) {
  'use strict';
  const shaders = {
    vertex: `
      attribute vec2 a_position;
      varying vec2 v_uv;
      void main() {
        v_uv = vec2(a_position.x * 0.5 + 0.5, 0.5 - a_position.y * 0.5);
        gl_Position = vec4(a_position, 0.0, 1.0);
      }
    `,
    fragment: `
      precision highp float;
      varying vec2 v_uv;
      uniform sampler2D u_day;
      uniform sampler2D u_night;
      uniform float u_time;
      uniform float u_theme;
      uniform vec2 u_pointer;
      uniform vec2 u_focus;
      uniform float u_hover;
      uniform vec2 u_resolution;

      float gaussian(vec2 p, vec2 center, vec2 radius) {
        vec2 q = (p - center) / radius;
        return exp(-dot(q, q) * 2.0);
      }
      float segmentDistance(vec2 p, vec2 a, vec2 b) {
        vec2 ab = b - a;
        return length(p - a - ab * clamp(dot(p - a, ab) / dot(ab, ab), 0.0, 1.0));
      }
      vec3 artwork(vec2 p) {
        // Register the two original poses before mixing, so a theme change has
        // one moving silhouette instead of two translucent sculpture edges.
        float side = smoothstep(0.44, 0.57, p.x);
        float scaleY = 1.02;
        float offsetY = -0.0275;
        float dayY = (p.y - u_theme * offsetY) / (1.0 + u_theme * (scaleY - 1.0));
        float nightY = dayY * scaleY + offsetY;
        float offsetX = 0.0018 * side;
        float dayX = p.x - u_theme * offsetX;
        vec2 dayP = vec2(dayX, dayY);
        vec2 nightP = vec2(dayX + offsetX, nightY);
        vec2 dayUV = vec2(0.0, 385.0 / 992.0) + dayP * vec2(840.0 / 1585.0, 425.0 / 992.0);
        vec2 nightUV = vec2(0.0, 404.0 / 992.0) + nightP * vec2(858.0 / 1585.0, 425.0 / 992.0);
        return mix(texture2D(u_day, dayUV).rgb, texture2D(u_night, nightUV).rgb, u_theme);
      }
      float sceneDepth(vec2 p) {
        float upright = gaussian(p, vec2(0.325, 0.48), vec2(0.115, 0.64));
        float ribbon = 1.0 - smoothstep(0.07, 0.19,
          segmentDistance(p, vec2(0.465, 0.88), vec2(0.695, 0.39)));
        return max(upright * 0.57, ribbon * 0.9);
      }
      void main() {
        float t = u_time;
        float aspect = u_resolution.y / max(u_resolution.x, 1.0);
        vec2 idleFocus = vec2(0.53 + sin(t * 0.30) * 0.17, 0.56 + cos(t * 0.23) * 0.18);
        vec2 focus = mix(idleFocus, u_focus, u_hover);
        vec2 lensDelta = (v_uv - focus) * vec2(1.0, aspect);
        float angle = atan(lensDelta.y, lensDelta.x);
        float radius = mix(0.145, 0.17, u_hover);
        float glassDistance = length(lensDelta) + sin(angle * 3.0 + t * 0.46) * 0.006
          + sin(angle * 5.0 - t * 0.31) * 0.003;
        float aperture = 1.0 - smoothstep(radius - 0.065, radius + 0.035, glassDistance);
        float reveal = aperture * mix(0.32, 1.0, u_hover);
        float rim = exp(-pow((glassDistance - radius + 0.012) * 95.0, 2.0)) * u_hover;
        vec2 refraction = (v_uv - focus) * aperture * 0.018 * u_hover;
        vec2 eye = u_pointer * vec2(0.012, 0.007)
          + vec2(sin(t * 0.28) * 0.0032, cos(t * 0.22) * 0.0018);
        vec2 p = v_uv;
        p += eye * sceneDepth(p) - refraction;
        vec3 base = artwork(p);
        float rg = base.r - base.g;
        float bg = base.b - base.g;
        float luminance = dot(base, vec3(0.2126, 0.7152, 0.0722));
        float plum = smoothstep(0.024, 0.085, rg) * smoothstep(0.009, 0.042, bg)
          * (1.0 - smoothstep(0.72, 0.93, luminance));
        float brass = smoothstep(0.055, 0.14, rg) * smoothstep(0.035, 0.15, base.g - base.b)
          * gaussian(p, vec2(0.418, 0.768), vec2(0.075, 0.17));
        float paper = gaussian(p, vec2(0.377, 0.43), vec2(0.038, 0.49))
          + gaussian(p, vec2(0.703, 0.66), vec2(0.065, 0.30));
        paper *= smoothstep(0.38, 0.73, luminance) * (1.0 - plum);
        paper = clamp(paper, 0.0, 1.0);

        float side = smoothstep(0.38, 0.48, p.x);
        vec3 leftNormal = normalize(vec3(0.14 + sin((p.x - 0.27) * 19.0) * 0.12, -0.08, 1.0));
        vec3 rightNormal = normalize(vec3(-0.25, -0.27 + sin(p.y * 3.6) * 0.07, 1.0));
        vec3 normal = normalize(mix(leftNormal, rightNormal, side));
        vec3 light = normalize(vec3(-0.36 + sin(t * 0.20) * 0.48 + u_pointer.x * 0.24,
          0.52 + cos(t * 0.15) * 0.13 + u_pointer.y * 0.12, 0.86));
        float diffuse = max(dot(normal, light), 0.0);
        vec3 halfVector = normalize(light + vec3(0.0, 0.0, 1.0));
        float satin = pow(max(dot(normal, halfVector), 0.0), 34.0);
        float sweepPosition = p.x * 0.93 + p.y * 0.24;
        float sweepCenter = 0.54 + sin(t * 0.48 + 0.5) * 0.40 + u_pointer.x * 0.12;
        float band = exp(-pow((sweepPosition - sweepCenter) * 9.0, 2.0));
        float flowing = p.x * 1.1 + sin(p.y * 6.4 - t * 0.52) * 0.085 - t * 0.035;
        float silk = pow(0.5 + 0.5 * sin(flowing * 24.0), 9.0);
        float filament = pow(0.5 + 0.5 * sin(flowing * 51.0 + p.y * 4.0), 38.0);
        vec3 warm = mix(vec3(1.0, 0.88, 0.71), vec3(1.0, 0.77, 0.69), u_theme);
        vec3 rose = mix(vec3(0.96, 0.81, 0.88), vec3(0.89, 0.67, 0.81), u_theme);
        vec3 linearBase = pow(max(base, vec3(0.0)), vec3(2.2));
        vec3 result = linearBase;
        vec3 velvet = linearBase * (0.86 + diffuse * 0.16 - band * 0.10)
          + mix(warm, rose, side * 0.44) * (satin * 0.012 + band * mix(0.09, 0.115, u_theme));
        vec3 pearl = mix(vec3(1.0, 0.85, 0.68), vec3(0.93, 0.73, 0.87), side);
        velvet += pearl * reveal * (0.025 + silk * 0.075 + filament * 0.028);
        result = mix(result, velvet, plum);
        result += warm * paper * (0.003 + band * 0.024 + reveal * silk * 0.023);
        result += warm * brass * (0.009 + pow(max(dot(normal, halfVector), 0.0), 14.0) * 0.052 + band * 0.05 + reveal * 0.028);
        result += pearl * rim * mix(0.005, 0.011, u_theme) * (0.18 + plum * 0.82);

        vec2 shadowCenter = vec2(0.505 - light.x * 0.026, 0.914 - u_pointer.y * 0.003);
        float floorShadow = gaussian(p, shadowCenter, vec2(0.285, 0.048));
        float floor = smoothstep(0.80, 0.94, p.y) * (1.0 - plum);
        result *= 1.0 - floorShadow * floor * mix(0.065, 0.13, u_theme);
        float caustic = gaussian(p, vec2(0.54 + light.x * 0.06, 0.922), vec2(0.22, 0.028));
        result += warm * caustic * floor * mix(0.007, 0.018, u_theme);
        float air = gaussian(p, vec2(0.54 + sin(t * 0.11) * 0.18, 0.35), vec2(0.62, 0.7));
        result += warm * air * (1.0 - plum) * mix(0.0012, 0.0025, u_theme);
        float projection = exp(-pow((p.x + sin(p.y * 3.6 - t * 0.30) * 0.11
          - 0.48 - sin(t * 0.36) * 0.22) * 9.0, 2.0));
        result += warm * (projection * mix(0.014, 0.011, u_theme) + reveal * 0.012)
          * (1.0 - plum) * (1.0 - paper * 0.7);
        // Feather every side, with a broader floor fade. Keep the sculpture
        // opaque while allowing photographic background and shadows to dissolve.
        float horizontal = smoothstep(0.0, 0.20, v_uv.x) * (1.0 - smoothstep(0.78, 1.0, v_uv.x));
        float top = smoothstep(0.0, 0.09, v_uv.y);
        float ground = 1.0 - smoothstep(0.84, 1.0, v_uv.y);
        float edge = horizontal * top * max(ground, plum);
        gl_FragColor = vec4(pow(max(result, vec3(0.0)), vec3(1.0 / 2.2)), edge);
      }
    `
  };
  if (typeof module === 'object' && module.exports) module.exports = shaders;
  else root.LexiVaultMotionShaders = Object.freeze(shaders);
})(typeof window === 'object' ? window : globalThis);
