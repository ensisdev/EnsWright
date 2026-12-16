package dev.ensisdev.enswright.example;

import java.util.concurrent.TimeUnit;
import org.openjdk.jmh.annotations.*;

@State(Scope.Thread)
@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.NANOSECONDS)
public class CalculationBenchmark {
    @Param({"100", "10000"}) public long size;
    @Benchmark public long calculate() { return Calculator.calculate(size); }
}
