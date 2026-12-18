export function AuthHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="mb-7">
      <h1 className="text-[clamp(2rem,3vw,2.55rem)] font-bold leading-[1.1] tracking-[-0.055em]">{title}</h1>
      {children && <p className="mt-3 text-steel">{children}</p>}
    </div>
  );
}
