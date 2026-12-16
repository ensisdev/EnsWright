package dev.ensisdev.enswright.benchmark;

import java.lang.invoke.*;
import java.util.concurrent.TimeUnit;
import org.openjdk.jmh.annotations.*;

/** Adapter for public static long method(long). Invocation overhead is included. */
@State(Scope.Thread)
@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.NANOSECONDS)
@Warmup(iterations=3, time=1)
@Measurement(iterations=5, time=1)
@Fork(2)
public class MethodBenchmark {
    @Param({"100", "1000", "10000"}) public long size;
    private MethodHandle target;

    @Setup public void setup() throws Throwable {
        String className = System.getProperty("enswright.target.class", "dev.ensisdev.enswright.benchmark.SampleTarget");
        String methodName = System.getProperty("enswright.target.method", "calculate");
        target = MethodHandles.publicLookup().findStatic(Class.forName(className), methodName,
            MethodType.methodType(long.class, long.class));
    }
    @Benchmark public long execute() throws Throwable { return (long) target.invokeExact(size); }
}
