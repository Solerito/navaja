"""Proveedor de IA del modo Preciso: interfaz, NVIDIA y Gemini, envío página a página y
limpieza de la respuesta.

Las llamadas al proveedor se hacen desde el proceso del servidor, nunca desde el proceso de
un trabajo: los trabajos leen PDF de desconocidos y no deben tener ni la clave ni salida a
internet (ver «Salida a internet de la API» en `docs/tareas.md`).
"""
