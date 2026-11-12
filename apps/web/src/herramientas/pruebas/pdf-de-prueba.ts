/**
 * PDF mínimo válido de una página, escrito a mano para no depender de
 * ninguna biblioteca en las pruebas. La tabla xref lleva offsets exactos.
 */

const OBJETOS = [
  "<< /Type /Catalog /Pages 2 0 R >>",
  "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
  "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
];

/** Construye el PDF con `relleno` bytes de comentario justo después de la cabecera. */
function construir(relleno: number): string {
  let texto = "%PDF-1.4\n";
  if (relleno === 1) {
    texto += "\n";
  } else if (relleno >= 2) {
    // Se rellena al principio para que startxref siga cerca del final.
    texto += `%${"x".repeat(relleno - 2)}\n`;
  }
  const offsets: number[] = [];
  OBJETOS.forEach((objeto, i) => {
    offsets.push(texto.length);
    texto += `${i + 1} 0 obj\n${objeto}\nendobj\n`;
  });
  const inicioXref = texto.length;
  texto += `xref\n0 ${OBJETOS.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) {
    texto += `${String(offset).padStart(10, "0")} 00000 n \n`;
  }
  texto += `trailer\n<< /Size ${OBJETOS.length + 1} /Root 1 0 R >>\n`;
  texto += `startxref\n${inicioXref}\n%%EOF\n`;
  return texto;
}

/** Texto del PDF con el tamaño exacto pedido (o el mínimo si no se pide). */
function textoDePdf(tamano?: number): string {
  const minimo = construir(0);
  if (tamano === undefined) {
    return minimo;
  }
  if (tamano < minimo.length) {
    throw new Error(`El PDF de prueba ocupa al menos ${minimo.length} bytes.`);
  }
  // El número de startxref puede ganar una cifra al rellenar: se ajusta a la baja.
  let relleno = tamano - minimo.length;
  let texto = construir(relleno);
  while (texto.length > tamano) {
    relleno -= 1;
    texto = construir(relleno);
  }
  // Como mucho falta un byte: un salto de línea al final sigue siendo válido.
  return texto + "\n".repeat(tamano - texto.length);
}

export interface OpcionesPdfDePrueba {
  nombre?: string;
  /** Tamaño exacto en bytes. */
  tamano?: number;
}

export function crearPdfDePrueba({
  nombre = "prueba.pdf",
  tamano,
}: OpcionesPdfDePrueba = {}): File {
  // Todo es ASCII: un carácter es un byte y los offsets cuadran.
  const bytes = new TextEncoder().encode(textoDePdf(tamano));
  return new File([bytes], nombre, { type: "application/pdf" });
}
