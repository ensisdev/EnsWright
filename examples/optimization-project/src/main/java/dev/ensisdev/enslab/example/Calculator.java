package dev.ensisdev.enswright.example;

public class Calculator {
    public static long calculate(long size) {
        long sum = 0;
        for (long i = 0; i < size; i++) sum += i;
        return sum;
    }
}
