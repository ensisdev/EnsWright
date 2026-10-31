package dev.ensisdev.enslab.example;

public class Calculator {
    public static long calculate(long size) {
        if (size <= 0) return 0;
        return size % 2 == 0 ? (size / 2) * (size - 1) : size * ((size - 1) / 2);
    }
}
