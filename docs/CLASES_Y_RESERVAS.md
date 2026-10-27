# Clases y reservas

Implementado el 2026-10-27. Reglas en `gym_management/classes.py`; transporte en `api/classes.py`.

## Modelo
- `GYM Class`: clase semanal de una sucursal (día, hora, duración, cupo, instructor, estado).
  Las ocurrencias no se guardan: se calculan desde el horario semanal.
- `GYM Class Booking`: reserva de un socio para una fecha. Solo se crea o cancela por el
  servicio (`flags.via_service`); no se borra. Clave de reintento única por negocio.

## Reglas (decisión del 2026-10-27, ajustables en `classes.py`)
- Reservar exige membresía que dé acceso en la fecha de la clase (misma evaluación del control de acceso).
- Hasta 14 días de anticipación; no se reserva una clase ya iniciada ni dos veces la misma.
- El cupo se comprueba bajo bloqueo de la fila de la clase.
- Se cancela hasta 2 horas antes; después solo con `gym.classes.manage`. Sin penalidad por inasistencia.
- Permisos: `gym.classes.read`, `gym.classes.book` (Recepcionista y Gerente), `gym.classes.manage` (Gerente; Administrador por `*`).

## Pendiente
- No hay casilla de licencia propia (a diferencia del POS): el módulo se controla con los permisos
  y la característica `gym`. Añadirla requiere tocar Core.
- Lista de espera, asistencia a la clase y clases de prueba sin membresía.
