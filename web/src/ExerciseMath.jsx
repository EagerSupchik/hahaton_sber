function Limit({ radical }) {
  return <>
    <munder><mo>lim</mo><mrow><mi>x</mi><mo>→</mo><mn>{radical ? '0' : '3'}</mn></mrow></munder>
    <mfrac>
      {radical ? <mrow><msqrt><mrow><mn>1</mn><mo>+</mo><mi>x</mi></mrow></msqrt><mo>−</mo><mn>1</mn></mrow> :
        <mrow><msup><mi>x</mi><mn>2</mn></msup><mo>−</mo><mn>9</mn></mrow>}
      {radical ? <mi>x</mi> : <mrow><mi>x</mi><mo>−</mo><mn>3</mn></mrow>}
    </mfrac>
  </>;
}

function Series({ ratio }) {
  return <>
    <munderover><mo>∑</mo><mrow><mi>n</mi><mo>=</mo><mn>1</mn></mrow><mo>∞</mo></munderover>
    <mfrac>
      {ratio ? <msup><mn>3</mn><mi>n</mi></msup> : <mn>1</mn>}
      {ratio ? <mrow><mi>n</mi><mo>!</mo></mrow> : <mrow><msup><mi>n</mi><mn>2</mn></msup><mo>+</mo><mn>1</mn></mrow>}
    </mfrac>
  </>;
}

const formulas = {
  'limit-radical': <Limit radical />,
  'limit-polynomial': <Limit />,
  'derivative-chain': <>
    <mi>f</mi><mo>(</mo><mi>x</mi><mo>)</mo><mo>=</mo>
    <msup><mrow><mo>(</mo><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mn>1</mn><mo>)</mo></mrow><mn>3</mn></msup>
  </>,
  'derivative-tangent': <>
    <mi>f</mi><mo>(</mo><mi>x</mi><mo>)</mo><mo>=</mo><msup><mi>x</mi><mn>3</mn></msup><mo>,</mo><mspace width=".5em" /><mi>x</mi><mo>=</mo><mn>2</mn>
  </>,
  'integral-substitution': <>
    <mo>∫</mo><mn>2</mn><mi>x</mi><mspace width=".2em" /><mi mathvariant="normal">cos</mi><mo stretchy="false">(</mo><msup><mi>x</mi><mn>2</mn></msup><mo stretchy="false">)</mo>
    <mspace width=".2em" /><mi mathvariant="normal">d</mi><mi>x</mi>
  </>,
  'integral-area': <>
    <mi>y</mi><mo>=</mo><msup><mi>x</mi><mn>2</mn></msup><mo>,</mo><mspace width=".5em" /><mi>x</mi><mo>=</mo><mn>0</mn><mo>,</mo><mspace width=".5em" /><mi>x</mi><mo>=</mo><mn>2</mn>
  </>,
  'series-comparison': <Series />,
  'series-ratio': <Series ratio />,
  'linear-system': <>
    <mo fence="true" stretchy="true">{'{'}</mo>
    <mtable columnalign="left">
      <mtr><mtd><mi>x</mi><mo>+</mo><mn>2</mn><mi>y</mi><mo>=</mo><mn>5</mn></mtd></mtr>
      <mtr><mtd><mn>3</mn><mi>x</mi><mo>−</mo><mi>y</mi><mo>=</mo><mn>1</mn></mtd></mtr>
    </mtable>
  </>,
  'linear-determinant': <>
    <mo fence="true" stretchy="true">(</mo>
    <mtable>
      <mtr><mtd><mn>2</mn></mtd><mtd><mn>1</mn></mtd></mtr>
      <mtr><mtd><mn>4</mn></mtd><mtd><mn>2</mn></mtd></mtr>
    </mtable>
    <mo fence="true" stretchy="true">)</mo>
  </>,
  'equation-separable': <>
    <msup><mi>y</mi><mo>′</mo></msup><mo>=</mo><mi>x</mi><mi>y</mi><mo>,</mo><mspace width=".5em" /><mi>y</mi><mo>(</mo><mn>0</mn><mo>)</mo><mo>=</mo><mn>2</mn>
  </>,
  'equation-initial': <>
    <msup><mi>y</mi><mo>′</mo></msup><mo>+</mo><mi>y</mi><mo>=</mo><mn>0</mn><mo>,</mo><mspace width=".5em" /><mi>y</mi><mo>(</mo><mn>0</mn><mo>)</mo><mo>=</mo><mn>3</mn>
  </>,
};

export function ExerciseMath({ id }) {
  return <math display="block">{formulas[id]}</math>;
}
